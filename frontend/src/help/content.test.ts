// 도움말 글의 검사. 화면이 쓰는 이름과 지표 목록은 원본 모듈에서 가져와 비교한다(목록을 여기에 다시 적지 않는다).

import { describe, expect, it } from 'vitest'
import { METRIC_LABELS } from '../format'
import { DEVICE_METRIC_ORDER, LIVE_LOAD_METRICS, LOAD_GRAPH_METRICS } from '../load'
import { LINUX_METRICS, LOAD_COMPARE_GRAPH_METRICS, SELF_METRICS, WINDOWS_METRICS } from '../series'
import { parseRoute, PROJECT_TABS } from '../route'
import { NO_RESULT, normalize, linkTargets, searchTopics, termsShown, uiNames, topicTexts, termTexts } from './text'
import { SCREEN_NAME, SCREEN_TOPIC, ROUTE_SCREEN, TAB_SCREEN, screenOf, type ScreenId } from './screens'
import { TERMS, TOPICS } from './topics'

// src 안의 화면 소스 파일 내용(도움말 폴더와 테스트 파일은 뺀다). 키는 이 파일 기준 상대 경로다.
const SOURCES = import.meta.glob(['../**/*.{ts,tsx}', '!../help/**', '!../**/*.test.ts'], {
  query: '?raw',
  import: 'default',
  eager: true,
}) as Record<string, string>

// 주석을 뺀다. 주석에만 있는 이름은 화면에 없는 것이다.
export function stripComments(text: string): string {
  return text.replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '')
}

// 이름이 화면 글자로 있는지 본다: 따옴표(' " `) 안이나 JSX 글 사이(> 와 <)에 있어야 한다. 식별자나 다른 곳의 글자는 세지 않는다.
export function hasVisibleText(source: string, name: string): boolean {
  const escaped = name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  return new RegExp(`(['"\`>])[^'"\`<>]*${escaped}[^'"\`<>]*(['"\`<])`).test(source)
}

function screenSource(): string {
  return Object.values(SOURCES).map(stripComments).join('\n')
}

const topicIds = new Set(TOPICS.map((topic) => topic.id))
const allTextBlocks = TOPICS.flatMap((topic) => topicTexts(topic))

describe('규칙 1: [[이름]]은 화면 소스에 있다', () => {
  const source = screenSource()
  const names = new Set<string>()
  for (const text of [...allTextBlocks, ...TERMS.flatMap((term) => termTexts(term))]) {
    for (const name of uiNames(text)) {
      names.add(name)
    }
  }
  it('이름이 하나 이상 있다', () => {
    expect(names.size).toBeGreaterThan(0)
  })
  for (const name of names) {
    it(`[[${name}]]`, () => {
      expect(hasVisibleText(source, name)).toBe(true)
    })
  }
  it('주석에만 있는 이름은 없는 것으로 본다', () => {
    const commentOnly = stripComments("// 측정 시작\n/* 측정 종료 */\nconst x = 1")
    expect(hasVisibleText(commentOnly, '측정 시작')).toBe(false)
    expect(hasVisibleText(commentOnly, '측정 종료')).toBe(false)
  })
  it('따옴표와 JSX 글 안의 이름은 있는 것으로 본다', () => {
    expect(hasVisibleText("label: '측정 시작'", '측정 시작')).toBe(true)
    expect(hasVisibleText('<button>측정 시작</button>', '측정 시작')).toBe(true)
    expect(hasVisibleText('const 측정시작 = 1', '측정 시작')).toBe(false)
  })
})

describe('규칙 2: 화면과 탭마다 주제가 있다', () => {
  const routeSource = SOURCES['../route.ts']
  const routeBlock = routeSource.slice(routeSource.indexOf('export type Route'), routeSource.indexOf('function positiveInt'))
  const routeNames = [...routeBlock.matchAll(/name: '([A-Za-z]+)'/g)].map((match) => match[1])

  it('경로 이름을 route.ts에서 읽었다', () => {
    expect(routeNames.length).toBeGreaterThan(0)
  })
  for (const name of routeNames) {
    it(`경로 ${name}`, () => {
      const screen = ROUTE_SCREEN[name]
      expect(screen).toBeDefined()
      expect(topicIds.has(SCREEN_TOPIC[screen])).toBe(true)
    })
  }
  for (const tab of PROJECT_TABS) {
    it(`프로젝트 탭 ${tab}`, () => {
      const screen = TAB_SCREEN[tab]
      expect(screen).toBeDefined()
      expect(topicIds.has(SCREEN_TOPIC[screen])).toBe(true)
    })
  }
})

describe('화면마다 처음 보이는 주제', () => {
  const expected: Record<ScreenId, string> = {
    home: 'start',
    map: 'map',
    runs: 'measure',
    devices: 'devices',
    llm: 'llm',
    run: 'results',
    compare: 'compare',
  }
  for (const [screen, topic] of Object.entries(expected)) {
    it(screen, () => {
      expect(SCREEN_TOPIC[screen as ScreenId]).toBe(topic)
    })
  }
  it('화면 이름이 모두 있다', () => {
    for (const screen of Object.keys(expected) as ScreenId[]) {
      expect(SCREEN_NAME[screen].length).toBeGreaterThan(0)
    }
  })
  it('경로와 탭을 화면으로 바꾼다', () => {
    expect(screenOf('project', 'llm')).toBe('llm')
    expect(screenOf('project')).toBe('map')
    expect(screenOf('run')).toBe('run')
    expect(screenOf('notFound')).toBe('home')
  })
})

describe('규칙 3: 화면이 쓰는 지표는 모두 용어에 있다', () => {
  const termMetrics = new Set(TERMS.flatMap((term) => term.metrics ?? []))
  const screenMetrics = new Set<string>([
    ...WINDOWS_METRICS,
    ...LINUX_METRICS,
    ...SELF_METRICS,
    ...LOAD_COMPARE_GRAPH_METRICS,
    ...LIVE_LOAD_METRICS.map((item) => item.metric),
    ...LOAD_GRAPH_METRICS.map((item) => item.metric),
    ...DEVICE_METRIC_ORDER,
    ...Object.keys(METRIC_LABELS),
  ])
  for (const metric of screenMetrics) {
    it(metric, () => {
      expect(termMetrics.has(metric)).toBe(true)
    })
  }
})

describe('규칙 4: 주제 링크는 있는 주제를 가리킨다', () => {
  for (const text of allTextBlocks) {
    for (const target of linkTargets(text)) {
      it(`{{${target}|…}}`, () => {
        expect(topicIds.has(target)).toBe(true)
      })
    }
  }
})

describe('전체 사용 순서의 주소는 실제 화면으로 간다', () => {
  const topic = TOPICS.find((item) => item.id === 'flow')
  const addresses = (topic ? topicTexts(topic) : []).flatMap((text) => text.match(/^#\/\S*/) ?? [])
  it('주소가 있다', () => {
    expect(addresses.length).toBeGreaterThan(0)
  })
  for (const address of addresses) {
    it(address, () => {
      const route = parseRoute(address.replace('번호', '1'))
      expect(route.name).not.toBe('notFound')
      const tab = address.match(/tab=(\w+)/)?.[1]
      if (tab !== undefined) {
        expect(route).toMatchObject({ tab })
      }
    })
  }
})

describe('필수 용어', () => {
  const required = [
    '프로젝트',
    '측정',
    '대상',
    '간격',
    '95백분위',
    '측정 공백',
    'CPU 사용률',
    '메모리 사용률',
    '디스크 읽기·쓰기',
    '네트워크 송수신',
    'SSH',
    'SSH 키',
    '서버 지문',
    'VM',
    '시각 차이',
    '자체 사용량',
    '부하 테스트',
    '시나리오',
    '가상 사용자',
    '초당 요청 수',
    '실패율',
    '첫 응답까지의 시간',
    '토큰',
    '초당 토큰',
    '온도(temperature)',
  ]
  const names = TERMS.map((term) => term.term)
  for (const name of required) {
    it(name, () => {
      expect(names).toContain(name)
    })
  }
})

describe('찾기', () => {
  it('빈 찾기어는 결과가 없다', () => {
    expect(searchTopics('', TOPICS, TERMS)).toEqual([])
    expect(searchTopics('   ', TOPICS, TERMS)).toEqual([])
  })
  it('띄어쓰기를 무시한다', () => {
    expect(searchTopics('CPU사용률', TOPICS, TERMS).length).toBeGreaterThan(0)
    expect(normalize(' C P U  사용률 ')).toBe('cpu사용률')
  })
  it('대소문자를 무시한다', () => {
    const lower = searchTopics('ssh', TOPICS, TERMS).map((hit) => hit.topic.id)
    const upper = searchTopics('SSH', TOPICS, TERMS).map((hit) => hit.topic.id)
    expect(lower).toEqual(upper)
    expect(lower.length).toBeGreaterThan(0)
  })
  it('찾는 내용이 없으면 안내 문구가 있다', () => {
    expect(searchTopics('없는단어xyzq', TOPICS, TERMS)).toEqual([])
    expect(NO_RESULT).toBe('찾는 내용이 없습니다.')
  })
  it('용어 안의 글도 찾는다', () => {
    const hits = searchTopics('서버 지문', TOPICS, TERMS)
    expect(hits.length).toBeGreaterThan(0)
  })
})

describe('찾기는 주제에 보이는 용어만 본다', () => {
  for (const topic of TOPICS) {
    for (const block of topic.blocks) {
      if (block.kind !== 'terms') {
        continue
      }
      const shown = termsShown(block.only, TERMS).map((term) => term.term)
      const hidden = TERMS.filter((term) => !shown.includes(term.term))
      for (const term of hidden) {
        it(`${topic.id}에서 숨은 용어 ${term.term}`, () => {
          const hits = searchTopics(term.term, TOPICS, TERMS).filter((hit) => hit.topic.id === topic.id)
          for (const hit of hits) {
            expect(hit.term === undefined || shown.includes(hit.term)).toBe(true)
          }
        })
      }
    }
  }
  it('VM을 찾을 때 결과 읽기는 VM 용어로 나오지 않는다(결과 읽기에 보이는 글 속 vmstat만 맞는다)', () => {
    const hits = searchTopics('VM', TOPICS, TERMS).filter((hit) => hit.topic.id === 'results')
    expect(hits.some((hit) => hit.term === 'VM')).toBe(false)
    expect(hits.every((hit) => normalize(hit.snippet).includes('vm'))).toBe(true)
  })
  it('VM 용어는 VM이 보이는 주제에서만 찾는다', () => {
    const ids = searchTopics('VM', TOPICS, TERMS).filter((hit) => hit.term === 'VM').map((hit) => hit.topic.id)
    expect(ids).toContain('terms')
    expect(ids).not.toContain('results')
  })
  it('용어로 찾은 곳에는 그 용어 이름이 붙는다', () => {
    const hit = searchTopics('서버 지문', TOPICS, TERMS).find((item) => item.term !== undefined)
    expect(hit?.term).toBeDefined()
    expect(TERMS.some((term) => term.term === hit?.term)).toBe(true)
  })
})

// ---- 처음 시작하기(사이클 49): 여섯 가지 제목, 제목마다 5단계 안, 따옴표로 적은 이름은 화면 코드에 있다 ----

describe('처음 시작하기', () => {
  const TITLES = ['이 PC만 재기', '주소로 부하 주기', '시나리오 파일로 부하 주기', '서버 함께 재기', '접속자 수를 바꿔 재기', 'LLM 비교']
  const blocks = TOPICS.find((topic) => topic.id === 'start')?.blocks ?? []

  it('여섯 가지 제목이 있고, 제목마다 5단계 안이다', () => {
    const headings = blocks.flatMap((block) => (block.kind === 'p' ? [block.text] : []))
    for (const title of TITLES) {
      expect(headings).toContain(title)
    }
    const stepLists = blocks.flatMap((block) => (block.kind === 'steps' ? [block.items] : []))
    expect(stepLists).toHaveLength(TITLES.length)
    for (const items of stepLists) {
      expect(items.length).toBeGreaterThan(0)
      expect(items.length).toBeLessThanOrEqual(5)
    }
  })

  it('따옴표로 적은 이름은 화면 코드(help 밖, 시험 밖)에 있다', () => {
    const code = Object.values(SOURCES).join('\n')
    const steps = blocks.flatMap((block) => (block.kind === 'steps' ? block.items : []))
    const quoted = steps.flatMap((step) => [...step.matchAll(/“([^”]+)”/g)].map((match) => match[1]))
    expect(quoted.length).toBeGreaterThan(0)
    expect(quoted.filter((name) => !code.includes(name))).toEqual([])
  })
})

// ---- 화면 파일을 받지 못할 때(사이클 47·49): index.html의 인라인 스크립트를 문자열로 읽어 가짜 window로 돌린다 ----

const INDEX_HTML = import.meta.glob('../../index.html', { query: '?raw', import: 'default', eager: true }) as Record<string, string>
const MAIN_TSX = SOURCES['../main.tsx'] ?? ''

type Listener = (event: { target: { tagName: string } }) => void

// 가짜 페이지 한 번 열기. storage와 reloads는 여러 번 여는 동안 같이 쓴다(새로고침을 흉내 낸다).
function openPage(storage: Map<string, string>, reloads: { count: number }, mounted = false) {
  const listeners: Record<string, Listener[]> = { error: [], load: [] }
  const root = { textContent: '' }
  const win = {
    __perfmanagerMounted: mounted,
    __perfmanagerBroken: undefined as boolean | undefined,
    addEventListener(type: string, listener: Listener) {
      listeners[type]?.push(listener)
    },
  }
  const doc = { getElementById: () => root }
  const session = {
    getItem: (key: string) => storage.get(key) ?? null,
    setItem: (key: string, value: string) => void storage.set(key, value),
    removeItem: (key: string) => void storage.delete(key),
  }
  const loc = { reload: () => void (reloads.count += 1) }
  const html = INDEX_HTML[Object.keys(INDEX_HTML)[0]] ?? ''
  const script = html.match(/<script>([\s\S]*?)<\/script>/)?.[1] ?? ''
  // 인라인 스크립트는 한 번만 실행된다(브라우저와 같다)
  new Function('window', 'document', 'sessionStorage', 'location', script)(win, doc, session, loc)
  return {
    win,
    root,
    fire(type: 'error' | 'load', tagName = 'LINK') {
      for (const listener of listeners[type] ?? []) {
        listener({ target: { tagName } })
      }
    },
  }
}

describe('화면 파일을 받지 못할 때', () => {
  it('CSS가 계속 실패하면 다시 불러오기 1번, 그 뒤에는 안내만', () => {
    const storage = new Map<string, string>()
    const reloads = { count: 0 }
    openPage(storage, reloads).fire('error', 'LINK')
    expect(reloads.count).toBe(1)
    const second = openPage(storage, reloads)
    second.fire('error', 'LINK')
    expect(reloads.count).toBe(1)
    expect(second.root.textContent).toBe('화면 파일을 불러오지 못했습니다. 새로고침하세요.')
    expect(second.win.__perfmanagerBroken).toBe(true)
  })
  it('스크립트가 계속 실패해도 다시 불러오기 1번', () => {
    const storage = new Map<string, string>()
    const reloads = { count: 0 }
    openPage(storage, reloads).fire('error', 'SCRIPT')
    const second = openPage(storage, reloads)
    second.fire('error', 'SCRIPT')
    expect(reloads.count).toBe(1)
    expect(second.root.textContent).toBe('화면 파일을 불러오지 못했습니다. 새로고침하세요.')
  })
  it('CSS가 한 번만 실패하면 정상 화면이고 표시는 load 뒤에 지워진다', () => {
    const storage = new Map<string, string>()
    const reloads = { count: 0 }
    openPage(storage, reloads).fire('error', 'LINK')
    const second = openPage(storage, reloads)
    second.fire('load')
    expect(reloads.count).toBe(1)
    expect(second.root.textContent).toBe('')
    expect(second.win.__perfmanagerBroken).toBeUndefined()
    expect(storage.has('perfmanager.reloaded')).toBe(false)
  })
  it('앱이 이미 뜬 뒤의 실패는 화면을 바꾸지 않고 표시만 남긴다', () => {
    const storage = new Map<string, string>()
    const reloads = { count: 0 }
    openPage(storage, reloads).fire('error', 'LINK')
    const page = openPage(storage, reloads, true)
    page.fire('error', 'LINK')
    expect(page.root.textContent).toBe('')
    expect(page.win.__perfmanagerBroken).toBe(true)
  })
  it('main.tsx는 안내 상태에서는 화면을 그리지 않는다', () => {
    expect(MAIN_TSX).toContain('__perfmanagerBroken')
  })
})
