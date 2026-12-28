import { describe, expect, it } from 'vitest'
import example from './plan-example.json'
import limits from './limits.json'
import { AI_RULES, FIELDS } from './guide'
import { changedConnectionIds } from '../refresh'

// 화면 소스 전부(도움말과 테스트 제외)를 읽어 금지한 것이 없는지 본다.
const SOURCES = import.meta.glob(['../**/*.{ts,tsx,css}', '!../help/**', '!../**/*.test.ts'], {
  query: '?raw',
  import: 'default',
  eager: true,
}) as Record<string, string>

describe('금지한 대화 상자와 떠나기 확인', () => {
  it('alert, confirm, prompt를 부르지 않는다', () => {
    const found = Object.entries(SOURCES).filter(([, text]) => /(^|[^A-Za-z_$.])(alert|confirm|prompt)\s*\(/.test(text))
    expect(found.map(([path]) => path)).toEqual([])
    const windowCalls = Object.values(SOURCES).filter((text) => /window\.(alert|confirm|prompt)\s*\(/.test(text))
    expect(windowCalls).toEqual([])
  })
  it('떠나기 확인(beforeunload)을 쓰지 않는다', () => {
    expect(Object.values(SOURCES).some((text) => text.includes('beforeunload'))).toBe(false)
  })
})

describe('AI 화면', () => {
  it('제목이 있다', () => {
    const page = Object.entries(SOURCES).find(([path]) => path.endsWith('pages/AiPage.tsx'))?.[1] ?? ''
    expect(page).toContain("'AI로 설정 - perfmanager'")
  })
  it('안내의 항목 표가 예시의 최상위 항목을 모두 다룬다', () => {
    const covered = new Set(FIELDS.map((row) => row.path.split(/[.[]/)[0]))
    for (const key of Object.keys(example)) {
      expect(covered.has(key)).toBe(true)
    }
  })
  it('안내의 숫자는 limits.json과 같다', () => {
    const text = FIELDS.map((row) => row.rule).join('\n')
    expect(text).toContain(`최대 ${limits.links}개`)
    expect(text).toContain(`${limits.prompts}개`)
    expect(text).toContain(`${limits.prompt_chars}자`)
    expect(text).toContain(`${limits.interval_sec[0]}~${limits.interval_sec[1]}`)
    expect(text).toContain(`${limits.duration_sec[0]}~${limits.duration_sec[1]}`)
    expect(text).toContain(`${limits.timeout_sec[0]}~${limits.timeout_sec[1]}`)
  })
  it('안내에 지킬 것이 있다', () => {
    expect(AI_RULES.some((rule) => rule.includes('비밀번호'))).toBe(true)
    expect(AI_RULES.some((rule) => rule.includes('지문'))).toBe(true)
  })
})

describe('다시 읽기: 접속 정보가 바뀐 장비만', () => {
  const before = [
    { id: 1, host: '10.0.0.1', port: 22, username: 'a', key_path: null },
    { id: 2, host: '10.0.0.2', port: 22, username: 'b', key_path: null },
    { id: 3, host: null, port: null, username: null, key_path: null, name: '이름만 바뀜' },
  ]
  it('주소가 바뀐 장비만 고른다', () => {
    const after = [
      { ...before[0], host: '10.0.0.9' },
      before[1],
      { ...before[2], name: '새 이름' },
    ]
    expect(changedConnectionIds(before, after)).toEqual([1])
  })
  it('바뀐 것이 없으면 아무것도 고르지 않는다', () => {
    expect(changedConnectionIds(before, before)).toEqual([])
  })
  it('새로 생긴 장비와 사라진 장비는 고르지 않는다', () => {
    const after = [before[0], { id: 9, host: '10.0.0.9', port: 22, username: 'z', key_path: null }]
    expect(changedConnectionIds(before, after)).toEqual([])
  })
})

import required from './required.json'

describe('필수 표시는 서버 모델과 같다', () => {
  const rowsByPath = new Map(FIELDS.map((row) => [row.path, row.need]))
  const expected: [string, string][] = []
  for (const field of required.project) expected.push(['project', field])
  for (const field of required['devices[]']) expected.push([`devices[].${field}`, field])
  for (const field of required['llm_models[]']) expected.push([`llm_models[].${field}`, field])
  for (const field of required.run) expected.push([`run.${field}`, field])
  for (const field of required['run.job.llm']) expected.push([`run.job.${field}`, field])
  for (const field of required['run.job.load']) expected.push([`run.job.${field}`, field])
  for (const [path] of expected) {
    it(`${path}은 필수로 적혀 있다`, () => {
      expect(rowsByPath.get(path)).toBe('필수')
    })
  }
})

describe('이름 붙은 단추와 그래프', () => {
  const read = (suffix: string) => Object.entries(SOURCES).find(([path]) => path.endsWith(suffix))?.[1] ?? ''
  it('장비 탭의 단추는 장비 이름을 붙인다', () => {
    const text = read('components/DeviceSection.tsx')
    for (const label of ['연결 확인', '삭제 확인', '삭제 취소', '삭제']) {
      expect(text).toContain(`\`\${device.name} ${label}\``)
    }
  })
  it('LLM 모델 탭의 단추는 모델 이름을 붙인다', () => {
    const text = read('components/LlmModelSection.tsx')
    expect(text).toContain('`${model.name} 연결 확인`')
    expect(text).toContain('`${model.name} 삭제 확인`')
  })
  it('프로젝트 목록의 삭제 줄은 프로젝트 이름을 붙인다', () => {
    const text = read('pages/ProjectsPage.tsx')
    expect(text).toContain('`${project.name} 삭제`')
    expect(text).toContain('`${project.name} 삭제 확인`')
  })
  it('그래프는 무엇인지 알리는 이름이 있다', () => {
    const text = read('components/Chart.tsx')
    expect(text).toContain('role="img"')
    expect(text).toContain('aria-label=')
  })
})
