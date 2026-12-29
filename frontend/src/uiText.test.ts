// 화면 글의 검사. 금지한 표현(note 클래스, 기본 대화 상자)과 Tip 글의 길이(60자 이하)를 본다.
// 검사 대상은 화면 소스다. 도움말 폴더와 테스트 파일은 뺀다.

import { describe, expect, it } from 'vitest'

const SOURCES = import.meta.glob(['./**/*.{ts,tsx}', '!./help/**', '!./**/*.test.{ts,tsx}'], {
  query: '?raw',
  import: 'default',
  eager: true,
}) as Record<string, string>

const TIP_MAX = 60

// 주석을 뺀다. 주석 속 글은 화면에 나오지 않는다.
export function stripComments(text: string): string {
  return text.replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '')
}

// className에 note 토큰이 있는 것(note-x 같은 다른 이름은 뺀다)
export function noteClassUses(text: string): string[] {
  return [...text.matchAll(/className\s*=\s*\{?\s*(["'`])([^"'`]*)\1/g)]
    .filter((match) => /(^|\s)note(\s|$)/.test(match[2]))
    .map((match) => match[0])
}

// window.confirm, window.alert, alert(, confirm(, prompt( 호출. ConfirmDialog 같은 이름은 세지 않는다.
export function dialogUses(text: string): string[] {
  return [...text.matchAll(/\bwindow\.(confirm|alert|prompt)\b|(?<![\w.$])(alert|confirm|prompt)\s*\(/g)].map((match) => match[0])
}

export type TipText = { text: string; dynamic: boolean }

// {…} 안의 식을 글로 바꾼다. 따옴표 글과 템플릿(변수 없음)만 글로 센다. 나머지는 길이를 잴 수 없다.
function expressionText(expr: string): { text: string; dynamic: boolean } {
  const literal = expr.match(/^(['"])([\s\S]*)\1$/)
  if (literal) {
    return { text: literal[2], dynamic: false }
  }
  if (/^`[^`$]*`$/.test(expr)) {
    return { text: expr.slice(1, -1), dynamic: false }
  }
  // 이름만 있는 식({tip})은 받아서 넘기는 값이다. 그 글은 넘기는 쪽의 tip="…" 값으로 따로 잰다(tipPropValues).
  if (/^[A-Za-z_$][\w$]*$/.test(expr)) {
    return { text: '', dynamic: false }
  }
  return { text: '', dynamic: true }
}

// tip="…" 또는 tip={'…'}로 넘기는 글. Field 같은 칸의 설명이 여기에 든다.
export function tipPropValues(text: string): string[] {
  return [...text.matchAll(/\btip=(?:"([^"]*)"|\{'([^']*)'\})/g)].map((match) => match[1] ?? match[2])
}

// Tip의 자식(글, {…} 식, 태그)을 화면에 보이는 글로 바꾼다. JSX처럼 줄바꿈 주변의 공백은 한 칸으로 합친다.
export function visibleText(children: string): TipText {
  let out = ''
  let dynamic = false
  let i = 0
  while (i < children.length) {
    const c = children[i]
    if (c === '{') {
      let depth = 0
      let j = i
      for (; j < children.length; j++) {
        if (children[j] === '{') depth++
        else if (children[j] === '}') {
          depth--
          if (depth === 0) break
        }
      }
      const piece = expressionText(children.slice(i + 1, j).trim())
      out += piece.text
      dynamic = dynamic || piece.dynamic
      i = j + 1
      continue
    }
    if (c === '<') {
      const close = children.indexOf('>', i)
      i = close < 0 ? children.length : close + 1
      out += ' '
      continue
    }
    let j = i
    while (j < children.length && children[j] !== '{' && children[j] !== '<') j++
    out += children
      .slice(i, j)
      .split('\n')
      .map((line) => line.trim())
      .filter((line) => line !== '')
      .join(' ')
    i = j
  }
  return { text: out.replace(/\s+/g, ' ').trim(), dynamic }
}

// 한 파일의 Tip 글. 여는 태그의 > 는 중괄호 밖에서 찾고, 글이 없는 Tip(/>)은 건너뛴다.
export function tipTexts(text: string): TipText[] {
  const found: TipText[] = []
  let from = 0
  for (;;) {
    const start = text.indexOf('<Tip', from)
    if (start < 0) break
    const next = text[start + 4]
    if (next !== undefined && !/[\s>/]/.test(next)) {
      from = start + 4
      continue
    }
    let depth = 0
    let quote: string | null = null
    let end = -1
    for (let i = start + 4; i < text.length; i++) {
      const c = text[i]
      if (quote !== null) {
        if (c === quote) quote = null
        continue
      }
      if (c === '"' || c === "'" || c === '`') quote = c
      else if (c === '{') depth++
      else if (c === '}') depth--
      else if (c === '>' && depth === 0) {
        end = i
        break
      }
    }
    if (end < 0) break
    if (text[end - 1] === '/') {
      from = end + 1
      continue
    }
    const close = text.indexOf('</Tip>', end)
    if (close < 0) break
    found.push(visibleText(text.slice(end + 1, close)))
    from = close + '</Tip>'.length
  }
  return found
}

describe('화면 소스에는 note 클래스가 없다', () => {
  for (const [file, text] of Object.entries(SOURCES)) {
    it(file, () => {
      expect(noteClassUses(stripComments(text))).toEqual([])
    })
  }
})

describe('화면 소스에는 기본 대화 상자가 없다', () => {
  for (const [file, text] of Object.entries(SOURCES)) {
    it(file, () => {
      expect(dialogUses(stripComments(text))).toEqual([])
    })
  }
})

describe(`Tip 글은 ${TIP_MAX}자 이하다`, () => {
  for (const [file, text] of Object.entries(SOURCES)) {
    const tips = tipTexts(stripComments(text))
    tips.forEach((tip, index) => {
      it(`${file} ${index + 1}번째 Tip: ${tip.text.slice(0, 20)}`, () => {
        expect(tip.dynamic, '글을 정적으로 잴 수 없습니다(변수 글)').toBe(false)
        expect([...tip.text].length).toBeLessThanOrEqual(TIP_MAX)
      })
    })
  }
})

describe(`tip="…" 으로 넘기는 설명도 ${TIP_MAX}자 이하다`, () => {
  for (const [file, text] of Object.entries(SOURCES)) {
    tipPropValues(stripComments(text)).forEach((value, index) => {
      it(`${file} ${index + 1}번째 tip 속성: ${value.slice(0, 20)}`, () => {
        expect([...value].length).toBeLessThanOrEqual(TIP_MAX)
      })
    })
  }
})

describe('검사 도구 자체', () => {
  it('tip 속성 글을 찾는다', () => {
    expect(tipPropValues('<Field tip="짧은 글" />')).toEqual(['짧은 글'])
    expect(tipPropValues("<Field tip={'작은 글'} />")).toEqual(['작은 글'])
  })
  it('이름만 있는 식은 받아 넘기는 값으로 본다', () => {
    expect(visibleText('{tip}')).toEqual({ text: '', dynamic: false })
  })
  it('여러 줄 Tip 글을 한 줄로 합친다', () => {
    expect(visibleText('첫 줄\n    둘째 줄').text).toBe('첫 줄 둘째 줄')
  })
  it("{' '} 조각을 공백으로 센다", () => {
    expect(visibleText("가{' '}나").text).toBe('가 나')
  })
  it('따옴표 글 자식은 글로 센다', () => {
    expect(visibleText("{'이것은 긴 글'}")).toEqual({ text: '이것은 긴 글', dynamic: false })
  })
  it('변수 자식은 정적으로 잴 수 없다고 표시한다', () => {
    expect(visibleText('{message.trim()}').dynamic).toBe(true)
  })
  it('글이 긴 Tip을 찾는다', () => {
    const long = 'a'.repeat(TIP_MAX + 1)
    const [tip] = tipTexts(`<Tip label="x">${long}</Tip>`)
    expect([...tip.text].length).toBeGreaterThan(TIP_MAX)
  })
  it('여러 줄 Tip을 찾는다', () => {
    const [tip] = tipTexts('<Tip label="x">\n  짧은\n  글\n</Tip>')
    expect(tip.text).toBe('짧은 글')
  })
  it('note 클래스를 찾고 note-x는 뺀다', () => {
    expect(noteClassUses('<p className="note">x</p>')).toHaveLength(1)
    expect(noteClassUses('<p className="note-x">x</p>')).toHaveLength(0)
  })
  it('기본 대화 상자를 찾고 ConfirmDialog는 뺀다', () => {
    expect(dialogUses("window.confirm('x')")).toHaveLength(1)
    expect(dialogUses("alert('x')")).toHaveLength(1)
    expect(dialogUses('<ConfirmDialog />')).toHaveLength(0)
  })
})
