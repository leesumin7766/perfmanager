// 28단계 파트 B: 측정 목록의 찾기, 거르기, 정렬, 고른 줄 정리. 순수 함수로 두고 테스트한다.

export type RunKind = 'all' | 'devices' | 'llm' | 'load'

export type RunRow = {
  id: number
  name: string
  status: string
  job_type?: string | null
  started_at: string | null
  ended_at?: string | null
}

// 종류 거르기. 작업이 없으면 장비만이다.
export function matchesKind(run: RunRow, kind: RunKind): boolean {
  if (kind === 'all') {
    return true
  }
  if (kind === 'devices') {
    return !run.job_type
  }
  return run.job_type === kind
}

// 찾기(이름, 대소문자 무시)와 종류 거르기를 함께 건다. 순서는 바꾸지 않는다.
export function filterRuns<T extends RunRow>(runs: T[], query: string, kind: RunKind): T[] {
  const text = query.trim().toLocaleLowerCase('ko-KR')
  return runs.filter((run) => matchesKind(run, kind) && (text === '' || run.name.toLocaleLowerCase('ko-KR').includes(text)))
}

export type SortKey = 'name' | 'started' | 'duration'
export type SortDir = 'asc' | 'desc'
export type RunSort = { key: SortKey; dir: SortDir } | null

// 걸린 시간(초). 끝나지 않았거나 시각을 읽지 못하면 null이다.
export function durationOf(run: RunRow): number | null {
  if (!run.started_at || !run.ended_at) {
    return null
  }
  const start = Date.parse(run.started_at.replace(' ', 'T'))
  const end = Date.parse(run.ended_at.replace(' ', 'T'))
  if (Number.isNaN(start) || Number.isNaN(end)) {
    return null
  }
  return Math.max(0, (end - start) / 1000)
}

// 정렬. 빈 값은 방향과 상관없이 항상 뒤에 간다. 정렬하지 않으면(null) 받은 순서(최근 순)다.
export function sortRuns<T extends RunRow>(runs: T[], sort: RunSort): T[] {
  if (sort === null) {
    return runs
  }
  const value = (run: T): string | number | null => {
    if (sort.key === 'name') {
      return run.name
    }
    if (sort.key === 'started') {
      return run.started_at
    }
    return durationOf(run)
  }
  const sign = sort.dir === 'asc' ? 1 : -1
  return [...runs].sort((a, b) => {
    const x = value(a)
    const y = value(b)
    if (x === null && y === null) {
      return 0
    }
    if (x === null) {
      return 1
    }
    if (y === null) {
      return -1
    }
    if (typeof x === 'number' && typeof y === 'number') {
      return (x - y) * sign
    }
    return String(x).localeCompare(String(y), 'ko-KR') * sign
  })
}

// 머리글을 누르는 차례: 처음 오름차순, 다음 내림차순, 그다음 정렬 없음.
export function nextRunSort(current: RunSort, key: SortKey): RunSort {
  if (current === null || current.key !== key) {
    return { key, dir: 'asc' }
  }
  if (current.dir === 'asc') {
    return { key, dir: 'desc' }
  }
  return null
}

// 거르기로 보이지 않게 된 줄은 고른 것에서 뺀다. 고른 순서는 그대로다.
export function pruneSelection(selected: number[], visibleIds: number[]): number[] {
  const visible = new Set(visibleIds)
  return selected.filter((id) => visible.has(id))
}
