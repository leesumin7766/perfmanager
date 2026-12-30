import { compareViewOf, runViewOf, type CompareView, type RunView } from './resultRules'
// 주소는 #/... 형식이다. 새로 고침과 뒤로 가기가 되도록 상태를 주소에 둔다.

// 프로젝트 화면의 탭. 주소의 ?tab= 값이다. 없으면 맵 탭이다(측정 탭은 ?tab=runs).
export type ProjectTab = 'map' | 'runs' | 'devices' | 'llm'
export const PROJECT_TABS: ProjectTab[] = ['map', 'runs', 'devices', 'llm']

export type Route =
  | { name: 'home' }
  | { name: 'project'; id: number; tab?: ProjectTab; again?: number; prefill?: StartPrefill } // again: 다시 측정할 측정 번호(?again=). prefill: 주소로 채울 새 측정 칸(?new=1)
  | { name: 'run'; id: number; view?: RunView }
  | { name: 'compare'; id: number; base: number | null; other: number | null; view?: CompareView }
  | { name: 'seriesResult'; id: number; first: number } // 차례 결과 표: 첫 측정 번호(#/projects/{id}/series/{첫 측정 번호})
  | { name: 'notFound' }

// 주소로 채우는 새 측정 칸(사이클 48). 시작하지 않는다. 비밀번호, 사용자 이름, 키 경로, 도구 경로, 시나리오 경로는 읽지 않는다.
export type StartPrefill = { kind: 'none' | 'load' | 'llm'; url?: string; users?: number; seconds?: number }
const PREFILL_KINDS: Record<string, StartPrefill['kind']> = { device: 'none', load: 'load', llm: 'llm' }

// 값이 틀리면 버린다(넣지 않는다): http/https 주소만, 사용자 정보가 있는 주소는 버린다.
function safeUrl(text: string | null): string | undefined {
  if (text === null || text.length > 2000 || /\s/.test(text)) {
    return undefined
  }
  try {
    const parsed = new URL(text)
    if ((parsed.protocol !== 'http:' && parsed.protocol !== 'https:') || parsed.username !== '' || parsed.password !== '' || parsed.hostname === '') {
      return undefined
    }
    return text
  } catch {
    return undefined
  }
}

function boundedInt(text: string | null, max: number): number | undefined {
  const value = positiveInt(text)
  return value !== null && value <= max ? value : undefined
}

export function prefillOf(query: URLSearchParams): StartPrefill | undefined {
  if (query.get('new') !== '1') {
    return undefined
  }
  const kind = PREFILL_KINDS[query.get('kind') ?? ''] ?? 'none'
  const url = safeUrl(query.get('url'))
  const users = boundedInt(query.get('users'), 1000)
  const seconds = boundedInt(query.get('seconds'), 86400)
  return {
    kind,
    ...(url === undefined ? {} : { url }),
    ...(users === undefined ? {} : { users }),
    ...(seconds === undefined ? {} : { seconds }),
  }
}

function positiveInt(text: string | null | undefined): number | null {
  if (text === null || text === undefined || !/^[1-9][0-9]*$/.test(text)) {
    return null
  }
  return Number(text)
}

export function parseRoute(hash: string): Route {
  const body = hash.startsWith('#') ? hash.slice(1) : hash
  const [pathPart, queryPart = ''] = body.split('?')
  const segments = pathPart.split('/').filter((segment) => segment !== '')
  if (segments.length === 0) {
    return { name: 'home' }
  }
  if (segments[0] === 'projects' && segments.length === 2) {
    const id = positiveInt(segments[1])
    if (id === null) {
      return { name: 'notFound' }
    }
    const query = new URLSearchParams(queryPart)
    const tab = projectTabOf(query.get('tab'))
    const again = positiveInt(query.get('again'))
    const prefill = prefillOf(query)
    return {
      name: 'project',
      id,
      ...(tab === null ? {} : { tab }),
      ...(again === null ? {} : { again }),
      ...(prefill === undefined ? {} : { prefill }),
    }
  }
  if (segments[0] === 'projects' && segments.length === 3 && segments[2] === 'compare') {
    const id = positiveInt(segments[1])
    if (id === null) {
      return { name: 'notFound' }
    }
    const query = new URLSearchParams(queryPart)
    const view = compareViewOf(query.get('view'))
    const route = { name: 'compare' as const, id, base: positiveInt(query.get('base')), other: positiveInt(query.get('other')) }
    return view === null ? route : { ...route, view }
  }
  if (segments[0] === 'projects' && segments.length === 4 && segments[2] === 'series') {
    const id = positiveInt(segments[1])
    const first = positiveInt(segments[3])
    if (id === null || first === null) {
      return { name: 'notFound' }
    }
    return { name: 'seriesResult', id, first }
  }
  if (segments[0] === 'runs' && segments.length === 2) {
    const id = positiveInt(segments[1])
    if (id === null) {
      return { name: 'notFound' }
    }
    const view = runViewOf(new URLSearchParams(queryPart).get('view'))
    return view === null ? { name: 'run', id } : { name: 'run', id, view }
  }
  return { name: 'notFound' }
}

function projectTabOf(text: string | null): ProjectTab | null {
  return PROJECT_TABS.find((tab) => tab === text) ?? null
}

export function routeHref(route: Route): string {
  switch (route.name) {
    case 'home':
      return '#/'
    case 'project': {
      const query = new URLSearchParams()
      if (route.tab) {
        query.set('tab', route.tab)
      }
      if (route.again !== undefined) {
        query.set('again', String(route.again))
      }
      const text = query.toString()
      return text === '' ? `#/projects/${route.id}` : `#/projects/${route.id}?${text}`
    }
    case 'run':
      return route.view ? `#/runs/${route.id}?view=${route.view}` : `#/runs/${route.id}`
    case 'seriesResult':
      return `#/projects/${route.id}/series/${route.first}`
    case 'compare': {
      const query = new URLSearchParams()
      if (route.base !== null) {
        query.set('base', String(route.base))
      }
      if (route.other !== null) {
        query.set('other', String(route.other))
      }
      if (route.view) {
        query.set('view', route.view)
      }
      const text = query.toString()
      return `#/projects/${route.id}/compare${text ? `?${text}` : ''}`
    }
    case 'notFound':
      return '#/missing'
  }
}
