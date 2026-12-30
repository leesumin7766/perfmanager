import { compareViewOf, runViewOf, type CompareView, type RunView } from './resultRules'
// 주소는 #/... 형식이다. 새로 고침과 뒤로 가기가 되도록 상태를 주소에 둔다.

// 프로젝트 화면의 탭. 주소의 ?tab= 값이다. 없으면 맵 탭이다(측정 탭은 ?tab=runs).
export type ProjectTab = 'map' | 'runs' | 'devices' | 'llm'
export const PROJECT_TABS: ProjectTab[] = ['map', 'runs', 'devices', 'llm']

export type Route =
  | { name: 'home' }
  | { name: 'project'; id: number; tab?: ProjectTab; again?: number } // again: 다시 측정할 측정 번호(?again=)
  | { name: 'run'; id: number; view?: RunView }
  | { name: 'compare'; id: number; base: number | null; other: number | null; view?: CompareView }
  | { name: 'seriesResult'; id: number; first: number } // 차례 결과 표: 첫 측정 번호(#/projects/{id}/series/{첫 측정 번호})
  | { name: 'notFound' }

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
    return {
      name: 'project',
      id,
      ...(tab === null ? {} : { tab }),
      ...(again === null ? {} : { again }),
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
