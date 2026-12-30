import { useEffect, useState } from 'react'
import { api, type Device, type RunInfo, type RunStats, type RunTarget } from '../api'
import { CompareGraphs, type CompareSideData, type GraphKey } from '../components/CompareGraphs'
import { CompareTable } from '../components/CompareTable'
import { LoadCompareSection } from '../components/LoadCompareTable'
import { isMixedOldResult } from '../load'
import { Crumbs, ErrorText } from '../components/common'
import { dashIfEmpty, formatDuration, parseLocalTime, statusLabel } from '../format'
import { useFetch } from '../hooks'
import { isDevice, KIND_NAME } from '../kinds'
import { routeHref } from '../route'
import { compareGraphKeys, compareScope } from '../load'
import { compareProblem, compareRows, hasMixedMemory, orderTargets, type CompareSide } from '../series'
import { measuredTargets, notStartedLabel } from '../runTargets'
import { rowsForStat, type CompareStat, type CompareView } from '../resultRules'
import { Alert, Badge, Icon, Segmented, Skeleton, Tabs } from '../components/ui'

type Loaded =
  | { problem: string }
  | { base: RunInfo; other: RunInfo; baseStats: RunStats; otherStats: RunStats; devices: Device[] }

const PICK_HINT = '비교할 측정 두 개를 찾을 수 없습니다. 프로젝트 화면의 측정 목록에서 끝난 측정 두 개를 고른 뒤 비교를 누르세요.'

// 측정 상태의 색. 글자는 statusLabel이 쓴다(색만으로 알리지 않는다).
function runTone(status: string): 'ok' | 'bad' | 'busy' | undefined {
  if (status === 'completed') {
    return 'ok'
  }
  if (status === 'failed') {
    return 'bad'
  }
  return status === 'running' ? 'busy' : undefined
}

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
// 부하 대상은 장비 비교 표에 넣지 않는다(부하 결과 표에서 따로 비교한다).
function sidesOf(run: RunInfo, stats: RunStats, deviceNames: string[]): CompareSide[] {
  return orderTargets(measuredTargets(run.targets), deviceNames).filter((target) => target.kind !== 'load').map((target: RunTarget) => ({
    name: target.name,
    kind: target.kind,
    metrics: stats.targets.find((stat) => stat.name === target.name)?.metrics ?? {},
    shortUntilSec: stats.targets.find((stat) => stat.name === target.name)?.short_until_sec ?? null,
  }))
}

// 위치 표시: 프로젝트 목록 / 프로젝트 이름 / 측정 비교
function CompareCrumbs({ id }: { id: number }) {
  const project = useFetch(`compare-project:${id}`, (_signal) => api.getProject(id))
  return (
    <Crumbs
      items={[
        { label: '프로젝트 목록', href: routeHref({ name: 'home' }) },
        { label: project.data?.name ?? '프로젝트', href: routeHref({ name: 'project', id }) },
        { label: '측정 비교' },
      ]}
    />
  )
}

export function ComparePage({ id, base, other, view }: { id: number; base: number | null; other: number | null; view: CompareView | null }) {
  useEffect(() => {
    document.title = '비교 - perfmanager'
  }, [])
  const [stat, setStat] = useState<CompareStat>('avg')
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


  if (loaded.loading) {
    return (
      <>
        <CompareCrumbs id={id} />
        <h1>측정 비교</h1>
        <Skeleton lines={5} />
      </>
    )
  }
  if (loaded.data === null) {
    return (
      <>
        <CompareCrumbs id={id} />
        <h1>측정 비교</h1>
        <ErrorText message={loaded.error} />
        {!loaded.error && <p>아직 내용을 불러오지 못했습니다. 연결되면 자동으로 다시 읽습니다.</p>}
      </>
    )
  }
  const data = loaded.data
  if ('problem' in data) {
    return (
      <>
        <CompareCrumbs id={id} />
        <h1>측정 비교</h1>
        <Alert tone="warn" title={data.problem} />
      </>
    )
  }

  const deviceNames = data.devices.map((device) => device.name)
  const baseSide: CompareSideData = { run: data.base, stats: data.baseStats }
  const otherSide: CompareSideData = { run: data.other, stats: data.otherStats }
  const baseSides = sidesOf(data.base, data.baseStats, deviceNames)
  const otherSides = sidesOf(data.other, data.otherStats, deviceNames)
  const rows = compareRows(baseSides, otherSides)
  // 장비 지표가 있는지는 장비가 있는지로 본다(perfmanager 자체 사용량은 모든 측정에 있다).
  const hasDevices = (run: RunInfo) => run.targets.some((target) => isDevice(target.kind))
  const scope = compareScope(
    { has_devices: hasDevices(data.base), job_type: data.base.job?.type },
    { has_devices: hasDevices(data.other), job_type: data.other.job?.type },
  )
  // 부하 측정이 끼었는데 두 쪽 모두 장비가 없으면 장비 비교는 없다고 알린다. 그 밖의 측정은 지금과 같다.
  // 옛 JMeter 결과(묶음 정보 없음)가 있으면 묶음과 요청이 섞였을 수 있다고 알린다
  const mixedOf = (run: RunInfo) =>
    run.job_result != null && isMixedOldResult(run.job?.tool ?? run.job_result.tool, Boolean(run.job?.simple), run.job_result)
  const baseMixed = mixedOf(data.base)
  const otherMixed = mixedOf(data.other)
  const anyLoad = data.base.job?.type === 'load' || data.other.job?.type === 'load'
  const hasDeviceTargets = hasDevices(data.base) || hasDevices(data.other) || !anyLoad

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
  // 부하 그래프는 둘 다 부하 측정일 때만 그리고, 부하 대상은 한 그래프에 겹친다.
  const keys: GraphKey[] = compareGraphKeys(
    orderTargets(combined, deviceNames)
      .filter((target) => target.kind !== 'self')
      .map((target, index) => ({ kind: target.kind, name: target.name, index })),
    scope.loadTable,
  )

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
  if (scope.notice !== null) {
    notices.push(scope.notice)
  }

  const tabs: { id: CompareView; label: string }[] = [
    ...(hasDeviceTargets ? [{ id: 'stats' as const, label: '통계' }] : []),
    ...(scope.loadTable ? [{ id: 'requests' as const, label: '요청' }] : []),
    { id: 'graphs' as const, label: '그래프' },
  ]
  const current: CompareView = view !== null && tabs.some((item) => item.id === view) ? view : tabs[0].id
  // 장비가 시작하지 못해 값이 없는 측정은 알린다(비교하지 않는다)
  const skippedNotes = [data.base, data.other].flatMap((run) => {
    const skipped = run.targets.filter((target) => notStartedLabel(target) !== null)
    return skipped.length === 0 ? [] : [`${run.name}: ${skipped.map((target) => `${target.name}(${notStartedLabel(target)})`).join(', ')}. 값이 없어 비교하지 않습니다.`]
  })
  const warnings = [...skippedNotes, ...notices]
  return (
    <>
      <CompareCrumbs id={id} />
      <div className="page-head">
        <div className="page-title">
          <h1>측정 비교</h1>
        </div>
      </div>
      <div className="versus">
        <div className="card card-pad side">
          <div className="cell-sub">기준</div>
          <div className="cell-main">{data.base.name}</div>
          <div className="cell-sub">
            시작 {dashIfEmpty(data.base.started_at)} · <Badge tone={runTone(data.base.status)}>{statusLabel(data.base.status)}</Badge> · 걸린 시간{' '}
            {formatDuration(durationSeconds(data.base))}
          </div>
        </div>
        <a className="button" href={routeHref({ name: 'compare', id, base: data.other.id, other: data.base.id, view: current })}>
          <Icon name="swap" />
          바꾸기
        </a>
        <div className="card card-pad side">
          <div className="cell-sub">비교</div>
          <div className="cell-main">{data.other.name}</div>
          <div className="cell-sub">
            시작 {dashIfEmpty(data.other.started_at)} · <Badge tone={runTone(data.other.status)}>{statusLabel(data.other.status)}</Badge> · 걸린 시간{' '}
            {formatDuration(durationSeconds(data.other))}
          </div>
        </div>
      </div>
      {warnings.length > 0 && (
        <Alert tone="warn" title="비교할 때 확인하세요">
          <ul>
            {warnings.map((notice) => (
              <li key={notice}>{notice}</li>
            ))}
          </ul>
        </Alert>
      )}
      <Tabs<CompareView>
        label="비교 보기"
        value={current}
        onChange={(next) => {
          window.location.hash = routeHref({ name: 'compare', id, base, other, view: next })
        }}
        tabs={tabs.map((item) => ({ id: item.id, label: item.label }))}
      />
      {current === 'stats' && (
        <div role="tabpanel" id="panel-stats" aria-labelledby="tab-stats" className="tab-panel">
          <Segmented<CompareStat>
            label="통계 고르기"
            value={stat}
            options={[
              { value: 'avg', label: '평균' },
              { value: 'max', label: '최대' },
              { value: 'p95', label: '95백분위' },
            ]}
            onChange={setStat}
          />
          <CompareTable rows={rowsForStat(rows, stat)} mixedMemory={mixedMemory} />
        </div>
      )}
      {current === 'requests' && (
        <div role="tabpanel" id="panel-requests" aria-labelledby="tab-requests" className="tab-panel">
          <LoadCompareSection
            base={data.base.job_result ?? null}
            other={data.other.job_result ?? null}
            baseMixed={baseMixed}
            otherMixed={otherMixed}
          />
        </div>
      )}
      {current === 'graphs' && (
        <div role="tabpanel" id="panel-graphs" aria-labelledby="tab-graphs" className="tab-panel">
          <div className="graph-grid">
            <CompareGraphs base={baseSide} other={otherSide} keys={keys} range={range} />
          </div>
        </div>
      )}
    </>
  )
}
