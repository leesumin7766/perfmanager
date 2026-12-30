// 화면과 도움말 주제의 연결. 화면(또는 프로젝트의 탭)을 새로 만들면 여기에도 넣는다.
// 테스트가 route.ts의 경로 이름과 탭 목록을 읽어, 빠진 연결이 있으면 실패하게 한다.

import { type ProjectTab } from '../route'

export type ScreenId = 'home' | 'map' | 'runs' | 'devices' | 'llm' | 'run' | 'compare'

// 화면마다 처음 보여 줄 주제
export const SCREEN_TOPIC: Record<ScreenId, string> = {
  home: 'start',
  map: 'map',
  runs: 'measure',
  devices: 'devices',
  llm: 'llm',
  run: 'results',
  compare: 'compare',
}

// 프로젝트의 탭 → 화면
export const TAB_SCREEN: Record<ProjectTab, ScreenId> = {
  map: 'map',
  runs: 'runs',
  devices: 'devices',
  llm: 'llm',
}

// 경로 이름 → 화면. notFound는 처음 화면으로 보낸다.
export const ROUTE_SCREEN: Record<string, ScreenId> = {
  home: 'home',
  project: 'map', // 탭이 없으면 맵이다(프로젝트 화면의 기본 탭)
  run: 'run',
  seriesResult: 'run', // 차례 결과 표는 측정 화면의 주제에 든다
  compare: 'compare',
  notFound: 'home',
}

export const SCREEN_NAME: Record<ScreenId, string> = {
  home: '프로젝트 목록',
  map: '장비 맵',
  runs: '측정',
  devices: '장비 목록',
  llm: 'LLM 모델',
  run: '측정 화면',
  compare: '비교',
}

export function screenOf(routeName: string, tab?: ProjectTab): ScreenId {
  if (routeName === 'project' && tab !== undefined) {
    return TAB_SCREEN[tab]
  }
  return ROUTE_SCREEN[routeName] ?? 'home'
}
