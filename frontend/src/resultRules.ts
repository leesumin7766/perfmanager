// 28단계 파트 D: 결과와 비교 화면의 순수 판단. 화면은 이 결과대로 보이기만 한다(값의 계산은 서버와 series.ts, llm.ts가 한다).

// ---- 측정 화면의 탭 ----

export type RunView = 'requests' | 'answers' | 'graphs' | 'stats' | 'targets'

export const RUN_VIEWS: RunView[] = ['requests', 'answers', 'graphs', 'stats', 'targets']

export const RUN_VIEW_LABEL: Record<RunView, string> = {
  requests: '요청',
  answers: '답변',
  graphs: '그래프',
  stats: '통계',
  targets: '대상',
}

// 보이는 탭. 부하, LLM, 장비가 있는지에 따라 다르다. 대상은 늘 있다.
export function availableRunViews(facts: { load: boolean; llm: boolean; devices: boolean; stats?: boolean }): RunView[] {
  const list: RunView[] = []
  if (facts.load) {
    list.push('requests')
  }
  if (facts.llm) {
    list.push('answers')
  }
  if (facts.load || facts.devices) {
    list.push('graphs')
  }
  if (facts.stats ?? facts.devices) {
    list.push('stats')
  }
  list.push('targets')
  return list
}

// 주소의 view가 없거나 보이지 않는 탭이면 처음 탭을 쓴다. LLM이면 답변, 그 밖에는 그래프, 그래프가 없으면 대상이다.
export function resolveRunView(requested: RunView | null, available: RunView[], llm: boolean): RunView {
  if (requested !== null && available.includes(requested)) {
    return requested
  }
  if (llm && available.includes('answers')) {
    return 'answers'
  }
  if (available.includes('graphs')) {
    return 'graphs'
  }
  return available[0]
}

// 주소의 view 값. 알 수 없는 값은 null이다.
export function runViewOf(text: string | null): RunView | null {
  return RUN_VIEWS.find((view) => view === text) ?? null
}

// 비교 화면의 탭
export type CompareView = 'stats' | 'requests' | 'graphs'

export function compareViewOf(text: string | null): CompareView | null {
  return (['stats', 'requests', 'graphs'] as const).find((view) => view === text) ?? null
}

// ---- 숫자 칸 ----

const KPI_LIMIT = 8

// 숫자 칸은 여덟 개까지 먼저 보인다. 나머지는 "모두 보기"로 연다.
export function kpiLimit<T>(items: T[], showAll: boolean): { shown: T[]; hidden: number } {
  if (showAll || items.length <= KPI_LIMIT) {
    return { shown: items, hidden: 0 }
  }
  return { shown: items.slice(0, KPI_LIMIT), hidden: items.length - KPI_LIMIT }
}

// 측정 중의 값이 지금 것인지. 마지막 값이 max(5초, 간격×3)보다 오래됐으면 지금 값이 아니다(화면에는 "-").
export function isFresh(lastAt: number | null, now: number, intervalSec: number): boolean {
  if (lastAt === null) {
    return false
  }
  const windowSec = Math.max(5, intervalSec * 3)
  return now - lastAt <= windowSec
}

// 부하 실패율은 0보다 크면 나쁜 쪽으로 보인다.
export function failureIsBad(percent: number | null): boolean {
  return percent !== null && percent > 0
}

// 시간을 지정한 측정의 진행률(0~100). 시간이 없으면 null이다.
export function progressPercent(elapsedSec: number, durationSec: number | null): number | null {
  if (durationSec === null || durationSec <= 0) {
    return null
  }
  return Math.min(100, Math.max(0, (elapsedSec / durationSec) * 100))
}

// ---- 표 ----

// 증감 표시: 커지면 ▲, 작아지면 ▼, 같거나 없으면 빈 칸. 색으로 좋고 나쁨을 나누지 않는다.
export function deltaMark(diff: number | null): '▲' | '▼' | '' {
  if (diff === null || diff === 0) {
    return ''
  }
  return diff > 0 ? '▲' : '▼'
}

// 비교 표의 통계 고르기: 평균, 최대, 95백분위 중 하나만 보인다.
export type CompareStat = 'avg' | 'max' | 'p95'

export function rowsForStat<T extends { stat: string }>(rows: T[], stat: CompareStat): T[] {
  return rows.filter((row) => row.stat === stat)
}

// ---- 답변 ----

// 질문 번호를 하나 옮긴다. 1부터 total까지만 간다.
export function stepIndex(current: number, total: number, delta: number): number {
  if (total <= 0) {
    return 1
  }
  return Math.min(total, Math.max(1, current + delta))
}

// 답변 상태가 아닌 실패 목록: 실패했거나 시작하지 못한 대상의 이름과 이유.
export function problemTargets(targets: { name: string; status: string; error: string | null; start_result?: string | null }[]): { name: string; reason: string }[] {
  return targets
    .filter((target) => target.status === 'failed' || (target.start_result ?? null) !== null)
    .map((target) => ({ name: target.name, reason: target.error ?? '이유가 없습니다.' }))
}
