import { api, type Device, type RunInfo, type RunStats, type RunTarget } from '../api'
import { CompareGraphs, type CompareSideData, type GraphKey } from '../components/CompareGraphs'
import { CompareTable } from '../components/CompareTable'
import { ErrorText, HomeLink } from '../components/common'
import { dashIfEmpty, formatDuration, parseLocalTime, statusLabel } from '../format'
import { useFetch } from '../hooks'
import { routeHref } from '../route'
import { compareProblem, compareRows, hasMixedMemory, orderTargets, type CompareSide } from '../series'

type Loaded =
  | { problem: string }
  | { base: RunInfo; other: RunInfo; baseStats: RunStats; otherStats: RunStats; devices: Device[] }

const KIND_NAME: Record<string, string> = { windows: 'Windows', linux: 'Linux', self: 'perfmanager' }
const PICK_HINT = '비교할 측정 두 개를 찾을 수 없습니다. 프로젝트 화면의 측정 목록에서 끝난 측정 두 개를 고른 뒤 비교를 누르세요.'

function seconds(text: string | null): number | null {
  const moment = text ? parseLocalTime(text) : null
  return moment ? moment.getTime() / 1000 : null
}

function durationSeconds(run: RunInfo): number {
  const started = seconds(run.started_at)
  const ended = seconds(run.ended_at)
  return started !== null && ended !== null && ended > started ? ended - started : 0
}

// 측정의 대상을 장비 순서대로 계산용 형식으로 바꾼다. 값은 서버 통계 그대로다.
function sidesOf(run: RunInfo, stats: RunStats, deviceNames: string[]): CompareSide[] {
  return orderTargets(run.targets, deviceNames).map((target: RunTarget) => ({
    name: target.name,
    kind: target.kind,
    metrics: stats.targets.find((stat) => stat.name === target.name)?.metrics ?? {},
  }))
}

export function ComparePage({ id, base, other }: { id: number; base: number | null; other: number | null }) {
  const loaded = useFetch<Loaded>(`compare:${id}:${base}:${other}`, async (signal) => {
    if (base === null || other === null) {
      return { problem: PICK_HINT }
    }
    if (base === other) {
      return { problem: '같은 측정끼리는 비교할 수 없습니다.' }
    }
    const [first, second] = await Promise.all([api.getRun(base, signal), api.getRun(other, signal)])
    const problem = compareProblem(id, first, second)
    if (problem !== null) {
      return { problem }
    }
    const [baseStats, otherStats, devices] = await Promise.all([
      api.getStats(first.id, signal),
      api.getStats(second.id, signal),
      api.listDevices(id, signal),
    ])
    return { base: first, other: second, baseStats, otherStats, devices }
  })

  const projectLink = (
    <p>
      <a href={routeHref({ name: 'project', id })}>프로젝트로 가기</a>
    </p>
  )

  if (loaded.loading) {
    return (
      <>
        <h1>측정 비교</h1>
        <p>불러오는 중입니다.</p>
        {projectLink}
        <HomeLink />
      </>
    )
  }
  if (loaded.data === null) {
    return (
      <>
        <h1>측정 비교</h1>
        <ErrorText message={loaded.error} />
        {!loaded.error && <p>아직 내용을 불러오지 못했습니다. 연결되면 자동으로 다시 읽습니다.</p>}
        {projectLink}
        <HomeLink />
      </>
    )
  }
  const data = loaded.data
  if ('problem' in data) {
    return (
      <>
        <h1>측정 비교</h1>
        <div className="warning">
          <p>{data.problem}</p>
        </div>
        {projectLink}
        <HomeLink />
      </>
    )
  }

  const deviceNames = data.devices.map((device) => device.name)
  const baseSide: CompareSideData = { run: data.base, stats: data.baseStats }
  const otherSide: CompareSideData = { run: data.other, stats: data.otherStats }
  const baseSides = sidesOf(data.base, data.baseStats, deviceNames)
  const otherSides = sidesOf(data.other, data.otherStats, deviceNames)
  const rows = compareRows(baseSides, otherSides)

  // 같은 이름인데 종류가 다른 장비
  const conflicts: string[] = []
  for (const target of data.base.targets) {
    const match = data.other.targets.find((item) => item.name === target.name)
    if (match && match.kind !== target.kind) {
      conflicts.push(
        `장비 '${target.name}'는 기준에서 ${KIND_NAME[target.kind]}, 비교에서 ${KIND_NAME[match.kind]}입니다. ` +
          '종류가 달라 비교하지 않고 따로 표시합니다.',
      )
    }
  }

  // 그래프 순서는 두 측정의 장비를 합친 순서다. 색은 이 순서로 정한다.
  const combined = [...data.base.targets]
  for (const target of data.other.targets) {
    if (!combined.some((item) => item.name === target.name && item.kind === target.kind)) {
      combined.push(target)
    }
  }
  const keys: GraphKey[] = orderTargets(combined, deviceNames)
    .filter((target) => target.kind !== 'self')
    .map((target, index) => ({ kind: target.kind, name: target.name, index }))

  const mixedMemory = hasMixedMemory([
    ...baseSides.map((side) => ({ kind: side.kind, hasMemory: side.metrics['mem_percent'] !== undefined })),
    ...otherSides.map((side) => ({ kind: side.kind, hasMemory: side.metrics['mem_percent'] !== undefined })),
  ])
  const range: [number, number] | undefined =
    Math.max(durationSeconds(data.base), durationSeconds(data.other)) > 0
      ? [0, Math.max(durationSeconds(data.base), durationSeconds(data.other))]
      : undefined

  const notices: string[] = []
  for (const [label, run] of [['기준', data.base], ['비교', data.other]] as const) {
    if (run.status === 'failed') {
      notices.push(`${label} 측정(${run.name})은 실패한 측정입니다. 저장된 값까지만 비교합니다.`)
    }
  }
  if (data.base.interval_sec !== data.other.interval_sec) {
    notices.push(
      `두 측정의 간격이 다릅니다(기준 ${data.base.interval_sec}초, 비교 ${data.other.interval_sec}초). ` +
        '공백은 각 측정의 간격으로 판단했습니다.',
    )
  }
  notices.push(...conflicts)
  if (mixedMemory) {
    notices.push('메모리는 Windows와 Linux의 계산 기준이 달라 직접 비교할 때 주의하세요.')
  }

  return (
    <>
      <h1>측정 비교</h1>
      <section className="section">
        <p>
          기준: <strong>{data.base.name}</strong> · 시작 {dashIfEmpty(data.base.started_at)} ·{' '}
          {statusLabel(data.base.status)} · 걸린 시간 {formatDuration(durationSeconds(data.base))}
        </p>
        <p>
          비교: <strong>{data.other.name}</strong> · 시작 {dashIfEmpty(data.other.started_at)} ·{' '}
          {statusLabel(data.other.status)} · 걸린 시간 {formatDuration(durationSeconds(data.other))}
        </p>
        <p>
          <a href={routeHref({ name: 'compare', id, base: data.other.id, other: data.base.id })}>서로 바꾸기</a>
        </p>
        {notices.map((notice) => (
          <div key={notice} className="notice">
            {notice}
          </div>
        ))}
      </section>
      <section className="section">
        <h2>통계 비교</h2>
        <CompareTable rows={rows} />
        <p className="note">차이는 비교 − 기준입니다. 증감률은 기준에 대한 비율이며, 기준이 0이면 -입니다.</p>
      </section>
      <section className="section">
        <h2>그래프</h2>
        <CompareGraphs base={baseSide} other={otherSide} keys={keys} range={range} />
      </section>
      {projectLink}
      <HomeLink />
    </>
  )
}
