// 차례로 재기(30단계 사이클 17)의 순수 판단: 접속자 수 칸 읽기, 검사, 요약 글자, 진행 줄.
// 접속자 수 칸은 쉼표로 여러 값을 받는다("10, 50, 100"). 한 값이면 지금과 같은 측정이다.
// (그래프 계산은 series.ts에 따로 있다.)

export const SERIES_MIN = 2
export const SERIES_MAX = 10
export const USERS_MIN = 1
export const USERS_MAX = 1000
export const REST_MAX = 600

export type UsersParse =
  | { ok: true; users: number[] }
  | { ok: false; message: string }

const USERS_MESSAGE = '접속자 수는 1부터 1000까지의 정수를 쉼표로 나눠 입력하세요.'

// 접속자 수 칸을 읽는다. 쉼표로 나누고 앞뒤 공백을 뗀다. 빈 값과 한 값(단일 측정)도 여기서 검사한다.
export function parseUsers(text: string): UsersParse {
  const parts = text.split(',').map((part) => part.trim())
  const users: number[] = []
  for (const part of parts) {
    if (!/^\d+$/.test(part)) {
      return { ok: false, message: USERS_MESSAGE }
    }
    const value = Number(part)
    if (value < USERS_MIN || value > USERS_MAX) {
      return { ok: false, message: USERS_MESSAGE }
    }
    users.push(value)
  }
  if (users.length > SERIES_MAX) {
    return { ok: false, message: `접속자 수는 한 번에 ${SERIES_MAX}개까지 넣을 수 있습니다.` }
  }
  if (new Set(users).size !== users.length) {
    return { ok: false, message: '접속자 수가 같은 값으로 두 번 들어 있습니다.' }
  }
  return { ok: true, users }
}

// 여러 값이면 차례로 잰다. 한 값이면 지금과 같은 측정이다.
export function isSeries(users: number[]): boolean {
  return users.length >= SERIES_MIN
}

// 사이 쉬는 시간 칸: 0부터 600까지의 정수다.
export function restOf(text: string): number | null {
  if (!/^\d+$/.test(text.trim())) {
    return null
  }
  const value = Number(text)
  return value >= 0 && value <= REST_MAX ? value : null
}

// 한 측정 시간(초)에 쉬는 시간을 더한 전체 시간: n번 재고 n-1번 쉰다.
// idleEachSec은 측정 하나의 작업 전후 유휴 합(31단계). 측정마다 더한다.
export function seriesSeconds(count: number, durationSec: number, restSec: number, idleEachSec: number = 0): number {
  return count * (durationSec + idleEachSec) + Math.max(0, count - 1) * restSec
}

// 시간을 "약 3분 20초" 식으로. 분이 없으면 초만, 초가 없으면 분만 쓴다.
export function approxText(seconds: number): string {
  const minutes = Math.floor(seconds / 60)
  const rest = seconds % 60
  const parts: string[] = []
  if (minutes > 0) {
    parts.push(`${minutes}분`)
  }
  if (rest > 0 || parts.length === 0) {
    parts.push(`${rest}초`)
  }
  return `약 ${parts.join(' ')}`
}

// 요약 한 줄: "접속자 10, 50, 100명 · 3번 · 약 3분 20초"
export function seriesSummary(users: number[], durationSec: number, restSec: number, idleEachSec: number = 0): string {
  return `접속자 ${users.join(', ')}명 · ${users.length}번 · ${approxText(seriesSeconds(users.length, durationSec, restSec, idleEachSec))}`
}

// 진행 줄: 지금 몇 번째인지와 그 접속자 수. done은 끝난 측정 수, total은 전체다.
export function progressText(done: number, users: number[]): string {
  const total = users.length
  const position = Math.min(done + 1, total)
  return `${position} / ${total} · 접속자 ${users[position - 1]}명`
}

// 화면을 열 때 보던 측정이 차례의 가장 최근 측정이었는가. 그때만 이 화면은 차례를 따라간다.
// (사용자가 차례 도중에 앞 측정을 일부러 다시 연 경우에는 따라가지 않는다.)
export function followingAtOpen(viewed: number, runIds: number[]): boolean {
  return runIds.length > 0 && runIds[runIds.length - 1] === viewed
}

// 따라갈 측정 번호: 보고 있는 측정이 차례의 것이고 끝났으며, 그보다 나중에 시작한 측정이 있을 때만.
// 차례가 끝난 뒤에도 마지막 측정으로 한 번 간다(runIds는 끝난 뒤에 받은 마지막 값이다).
export function followTarget(viewed: number, runIds: number[], finished: boolean): number | null {
  if (!finished || runIds.length === 0 || !runIds.includes(viewed)) {
    return null
  }
  const latest = runIds[runIds.length - 1]
  return latest !== viewed ? latest : null
}

// ---- 차례 결과 표(사이클 18): 값은 각 측정에 저장된 값을 그대로 옮긴다. 좋고 나쁨은 말하지 않는다. ----

export type SeriesRowInput = {
  users: number
  overall: { count: number; rps: number | null; avg: number | null; p95: number | null; failure_percent: number | null } | null
  devices: Record<string, { cpu: number | null; mem: number | null }>
}

export type SeriesCell = { cpu: number | null; mem: number | null }

export type SeriesTable = {
  devices: string[] // 장비 열의 순서(처음 나온 순서)
  rows: {
    users: number
    count: number | null
    rps: number | null
    avg: number | null
    p95: number | null
    failure: number | null
    cells: Record<string, SeriesCell>
  }[]
}

export function seriesTable(items: SeriesRowInput[]): SeriesTable {
  const devices: string[] = []
  for (const item of items) {
    for (const name of Object.keys(item.devices)) {
      if (!devices.includes(name)) {
        devices.push(name)
      }
    }
  }
  const rows = items.map((item) => ({
    users: item.users,
    count: item.overall?.count ?? null,
    rps: item.overall?.rps ?? null,
    avg: item.overall?.avg ?? null,
    p95: item.overall?.p95 ?? null,
    failure: item.overall?.failure_percent ?? null,
    cells: Object.fromEntries(devices.map((name) => [name, item.devices[name] ?? { cpu: null, mem: null }])),
  }))
  return { devices, rows }
}

// 표 칸의 글자: 값이 없으면 "-"(0으로 채우지 않는다)
export function cellText(value: number | null, digits = 1): string {
  return value === null ? '-' : value.toFixed(digits)
}
