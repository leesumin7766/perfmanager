// 그래프 데이터 계산. 화면 코드에 계산을 두지 않으려고 여기에 모았다.
import uPlot from 'uplot'
import { isStreaming, mixedMemoryBasis } from './kinds'
import { parseLocalTime } from './format'

export type Point = { t: number; v: number } // t는 PC 현지 시각을 초로 나타낸 값
type Line = { xs: number[]; ys: (number | null)[] }

const PALETTE = ['#0072B2', '#D55E00', '#009E73', '#7A3E9D']

// 장비마다 색 하나. 네 개가 넘으면 색을 반복하고 점선으로 구분한다.
export function lineStyle(index: number): { stroke: string; dash: number[] } {
  return { stroke: PALETTE[index % PALETTE.length], dash: index >= PALETTE.length ? [6, 4] : [] }
}

// "YYYY-MM-DD HH:MM:SS" 형식의 값을 점으로 바꾼다. 읽을 수 없는 값은 버린다.
// 같은 초의 값은 모두 남긴다(서버가 준 순서를 지킨다).
export function toPoints(rows: { time: string; value: number }[]): Point[] {
  const points: Point[] = []
  for (const row of rows) {
    const moment = parseLocalTime(row.time)
    if (moment) {
      points.push({ t: moment.getTime() / 1000, v: row.value })
    }
  }
  return points.sort((a, b) => a.t - b.t) // sort는 같은 시각의 순서를 유지한다
}

// 이웃한 두 값의 차이가 간격 × 2 + 1초 이상이면 그 사이에 null을 넣어 선을 끊는다.
// 서버의 측정 공백 기준과 같다. 공백 판단은 실제 시각으로 하고,
// 같은 초에 값이 여러 개면 그 1초 안에 k/n초씩 나누어 그린다(그릴 때만).
export function toLine(points: Point[], intervalSec: number): Line {
  const limit = intervalSec * 2 + 1
  const drawnX: number[] = []
  let start = 0
  while (start < points.length) {
    const second = Math.floor(points[start].t)
    let end = start
    while (end < points.length && Math.floor(points[end].t) === second) {
      end += 1
    }
    const count = end - start
    for (let k = 0; k < count; k += 1) {
      drawnX.push(second + k / count)
    }
    start = end
  }
  const xs: number[] = []
  const ys: (number | null)[] = []
  points.forEach((point, index) => {
    if (index > 0 && point.t - points[index - 1].t >= limit) {
      xs.push((drawnX[index - 1] + drawnX[index]) / 2)
      ys.push(null)
    }
    xs.push(drawnX[index])
    ys.push(point.v)
  })
  return { xs, ys }
}

// 서로 다른 시각의 장비 값을 한 표로 합친다. 다른 장비에만 있는 시각은 undefined가 되어 선이 이어지고,
// 공백 표시(null)는 그대로 남아 선을 끊는다.
export function joinLines(lines: Line[]): uPlot.AlignedData {
  if (lines.length === 0) {
    return [[]]
  }
  const tables = lines.map((line) => [line.xs, line.ys] as uPlot.AlignedData)
  // 공백 null은 주변의 빈 칸(다른 장비의 시각)까지 넓혀 공백 안을 모두 끊는다.
  // 간격 때문에 비어 있는 곳은 undefined로 남아 선이 이어진다.
  const modes = tables.map((table) => table.map(() => 2 as uPlot.JoinNullMode))
  return uPlot.join(tables, modes)
}

// 가로축 눈금 표시: 시:분:초
export function formatClock(epochSeconds: number): string {
  const date = new Date(epochSeconds * 1000)
  const pad = (value: number) => String(value).padStart(2, '0')
  return `${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`
}

// 이미 받은 마지막 값부터 다시 받을 때 쓰는 기준 시각. 1초 앞에서 받아 같은 초의 늦은 값을 놓치지 않는다.
export function afterText(lastEpochSeconds: number): string {
  const date = new Date((lastEpochSeconds - 1) * 1000)
  const pad = (value: number) => String(value).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ` +
    `${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`
}

// 다시 받은 값은 받은 첫 시각부터 기존 값을 바꾼다. 서버가 준 값은 빠짐없이 같은 순서로 있으므로
// 그 뒤의 기존 값은 모두 버리고 새 값을 붙인다. 같은 초의 늦은 값도 이 방식으로 빠지지 않는다.
export function mergePoints(existing: Point[], added: Point[]): Point[] {
  if (added.length === 0) {
    return existing
  }
  const from = added[0].t
  let cut = existing.length
  while (cut > 0 && existing[cut - 1].t >= from) {
    cut -= 1 // 뒤쪽에서부터 바뀔 값만 찾는다
  }
  return cut === existing.length ? existing.concat(added) : existing.slice(0, cut).concat(added)
}

// 지표 순서. 표와 그래프가 같은 순서를 쓴다.
export const WINDOWS_METRICS = [
  'cpu_percent',
  'mem_percent',
  'disk_read_bytes_per_sec',
  'disk_write_bytes_per_sec',
  'net_recv_bytes_per_sec',
  'net_sent_bytes_per_sec',
] as const
export const LINUX_METRICS = ['cpu_percent', 'mem_percent', 'disk_read_bytes_per_sec', 'disk_write_bytes_per_sec'] as const
export const SELF_METRICS = ['cpu_percent', 'mem_percent'] as const

// 부하 대상의 경과 시간 비교 그래프에 쓰는 지표. 부하 결과 표와는 별개다.
export const LOAD_COMPARE_GRAPH_METRICS = ['load_requests_per_sec', 'load_response_avg_ms'] as const

export function metricsFor(kind: string): readonly string[] {
  if (isStreaming(kind)) {
    return WINDOWS_METRICS
  }
  if (kind === 'load') {
    return LOAD_COMPARE_GRAPH_METRICS
  }
  return kind === 'linux' ? LINUX_METRICS : SELF_METRICS
}

// 장비는 등록한 순서대로, perfmanager 자체 사용량은 맨 뒤에 둔다. 같은 순위는 원래 순서를 지킨다.
export function orderTargets<T extends { name: string }>(targets: T[], deviceNames: string[]): T[] {
  const rank = (name: string) => {
    const position = deviceNames.indexOf(name)
    return position < 0 ? Number.MAX_SAFE_INTEGER : position
  }
  return targets
    .map((target, index) => ({ target, index }))
    .sort((a, b) => rank(a.target.name) - rank(b.target.name) || a.index - b.index)
    .map((entry) => entry.target)
}

export type Gap = { start: string; end: string; seconds: number }
// 그래프 배경의 구간. 색과 이름은 LLM 요청 구간에만 붙는다(측정 공백은 기본 색).
export type Band = { start: number; end: number; color?: string; label?: string }

// 측정 공백을 그래프 배경으로 칠할 구간(초 단위 시각)
export function gapBands(gaps: Gap[]): Band[] {
  const bands: Band[] = []
  for (const gap of gaps) {
    const start = parseLocalTime(gap.start)
    const end = parseLocalTime(gap.end)
    if (start && end) {
      bands.push({ start: start.getTime() / 1000, end: end.getTime() / 1000 })
    }
  }
  return bands
}

export type GraphInput = {
  name: string
  index: number // 색을 정하는 장비 순서(한 화면에서 같은 장비는 같은 색)
  intervalSec: number
  gaps: Gap[]
  rows: { time: string; value: number }[]
  origin?: number // 있으면 이 시각(초)부터 지난 초로 가로축을 잡는다(비교 화면)
  stroke?: string // 있으면 색과 점선을 이것으로 쓴다
  dash?: number[]
}

type GraphLine = { label: string; index: number; points: boolean; stroke?: string; dash?: number[] }

export type GraphData = {
  data: uPlot.AlignedData
  lines: GraphLine[]
  bands: Band[]
}

// 결과 그래프 한 장의 데이터: 값 읽기, 공백 넣기, 합치기를 한 번에 한다.
// 값이 한 개뿐인 장비는 선이 그려지지 않으므로 점으로 그린다.
export function buildGraphData(inputs: GraphInput[]): GraphData {
  const lines: GraphLine[] = []
  const series: Line[] = []
  const bands: Band[] = []
  for (const input of inputs) {
    const origin = input.origin ?? 0
    const points = input.origin === undefined
      ? toPoints(input.rows)
      : toPoints(input.rows).map((point) => ({ t: point.t - origin, v: point.v }))
    series.push(toLine(points, input.intervalSec))
    lines.push({ label: input.name, index: input.index, points: points.length === 1, stroke: input.stroke, dash: input.dash })
    bands.push(...gapBands(input.gaps))
  }
  return { data: joinLines(series), lines, bands }
}

// 바이트 축 눈금: 1024의 배수(1, 2, 5, 10, 20, 50, ...)에서 고른다. 눈금은 최대 6칸 안쪽이다.
const BYTE_STEPS = [1, 2, 5, 10, 20, 50, 100, 200, 500]
export function byteTicks(max: number): number[] {
  if (!(max > 0)) {
    return [0]
  }
  for (let power = 0; power <= 6; power += 1) {
    for (const multiple of BYTE_STEPS) {
      const step = multiple * 1024 ** power
      const count = Math.floor(max / step)
      if (count <= 6) {
        const ticks: number[] = []
        for (let k = 0; k <= count; k += 1) {
          ticks.push(k * step)
        }
        return ticks
      }
    }
  }
  return [0]
}

// 메모리 값이 계산 기준이 다른 장비에 둘 이상 있을 때만 계산 기준 안내를 붙인다(kinds.ts에서 판단한다).
export function hasMixedMemory(sides: { kind: string; hasMemory: boolean }[]): boolean {
  return mixedMemoryBasis(sides)
}

// 기준 측정은 먼저 시작한 쪽이다. 시작 시각이 같으면 번호가 작은 쪽이다.
export function pickBase<T extends { id: number; started_at: string | null }>(first: T, second: T): [T, T] {
  const a = first.started_at ?? ''
  const b = second.started_at ?? ''
  if (a < b || (a === b && first.id < second.id)) {
    return [first, second]
  }
  return [second, first]
}

// 비교할 수 없는 이유. 없으면 null이다.
export function compareProblem(
  projectId: number,
  base: { id: number; project_id: number; status: string },
  other: { id: number; project_id: number; status: string },
): string | null {
  if (base.id === other.id) {
    return '같은 측정끼리는 비교할 수 없습니다.'
  }
  if (base.project_id !== projectId || other.project_id !== projectId) {
    return '이 프로젝트에 없는 측정입니다. 프로젝트 화면에서 다시 고르세요.'
  }
  if (base.status === 'running' || other.status === 'running') {
    return '진행 중인 측정은 비교할 수 없습니다. 끝난 뒤에 다시 고르세요.'
  }
  return null
}

type CompareSummary = { count: number; avg: number; max: number; p95: number }
export type CompareSide = { name: string; kind: string; metrics: Record<string, CompareSummary>; shortUntilSec?: number | null }
export type CompareStat = 'avg' | 'max' | 'p95'
const COMPARE_STATS: CompareStat[] = ['avg', 'max', 'p95']
export type CompareRow = {
  name: string
  kind: string
  metric: string
  stat: CompareStat
  base: number | null
  other: number | null
  diff: number | null // 비교 − 기준, 반올림 전 값
  percent: number | null // 기준이 0이면 null
  baseShortUntilSec?: number | null // 평균 칸에만: 기준 장비가 이 초까지만 값이 있다
  otherShortUntilSec?: number | null // 평균 칸에만: 비교 장비가 이 초까지만 값이 있다
}

// 장비 이름과 종류가 모두 같아야 같은 장비다. 이름이 같아도 종류가 다르면 따로 적는다.
// 한쪽에만 있는 장비와 지표는 없는 쪽을 null로 둔다(0으로 채우지 않는다).
export function compareRows(base: CompareSide[], other: CompareSide[]): CompareRow[] {
  const entries = new Map<string, { name: string; kind: string; base: CompareSide | null; other: CompareSide | null }>()
  for (const side of base) {
    entries.set(`${side.kind}:${side.name}`, { name: side.name, kind: side.kind, base: side, other: null })
  }
  for (const side of other) {
    const key = `${side.kind}:${side.name}`
    const entry = entries.get(key)
    if (entry) {
      entry.other = side
    } else {
      entries.set(key, { name: side.name, kind: side.kind, base: null, other: side })
    }
  }
  const rows: CompareRow[] = []
  for (const entry of entries.values()) {
    for (const metric of metricsFor(entry.kind)) {
      for (const stat of COMPARE_STATS) {
        const baseValue = entry.base?.metrics[metric]?.[stat] ?? null
        const otherValue = entry.other?.metrics[metric]?.[stat] ?? null
        const diff = baseValue !== null && otherValue !== null ? otherValue - baseValue : null
        const percent = diff !== null && baseValue !== null && baseValue !== 0 ? (diff / baseValue) * 100 : null
        const short = stat === 'avg'
          ? { baseShortUntilSec: entry.base?.shortUntilSec ?? null, otherShortUntilSec: entry.other?.shortUntilSec ?? null }
          : {}
        rows.push({ name: entry.name, kind: entry.kind, metric, stat, base: baseValue, other: otherValue, diff, percent, ...short })
      }
    }
  }
  return rows
}
