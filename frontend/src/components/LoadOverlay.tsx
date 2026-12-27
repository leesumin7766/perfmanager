import { useCallback, useMemo, useState } from 'react'
import { api, type RunInfo, type RunStats, type RunTarget } from '../api'
import { LineChart, type ChartLine } from './Chart'
import { ErrorText } from './common'
import { metricLabel, parseLocalTime } from '../format'
import { useFetch, type FetchState } from '../hooks'
import {
  availableDeviceMetrics,
  availableLoadMetrics,
  LOAD_GRAPH_METRICS,
  OVERLAY_SYNC_KEY,
  overlayPlan,
  padToRange,
  sameRange,
  sharedRange,
  zoomOf,
  type Range,
} from '../load'
import { buildGraphData, WINDOWS_METRICS, type Gap, type GraphData } from '../series'

function seconds(text: string | null): number | null {
  const moment = text ? parseLocalTime(text) : null
  return moment ? moment.getTime() / 1000 : null
}

// 처음 고르는 지표. 기록된 것 가운데 이것을 먼저 고르고, 없으면 기록된 것 가운데 앞의 둘을 고른다.
function defaultPicks(available: string[], preferred: string[]): string[] {
  const picked = preferred.filter((metric) => available.includes(metric))
  return picked.length > 0 ? picked : available.slice(0, 2)
}

// 부하 지표 하나. 가로축은 측정 전체 구간이고, 확대는 공유 상태(zoom)를 따른다.
function LoadMetricGraph({
  runId,
  target,
  metric,
  percent,
  gaps,
  range,
  zoom,
  onScale,
}: {
  runId: number
  target: string
  metric: string
  percent: boolean
  gaps: Gap[]
  range: Range
  zoom: Range | null
  onScale: (min: number, max: number) => void
}) {
  const graph: FetchState<GraphData> = useFetch(`load-graph:${runId}:${target}:${metric}`, async (signal) => {
    const list = await api.getSamples(runId, target, metric, undefined, signal)
    return buildGraphData([{ name: target, index: 0, intervalSec: 1, gaps, rows: list.samples }])
  })
  const data = useMemo(() => (graph.data ? padToRange(graph.data.data, range) : null), [graph.data, range])
  if (graph.loading) {
    return <p>그래프 데이터를 불러오는 중입니다.</p>
  }
  if (graph.data === null || data === null) {
    return (
      <>
        <ErrorText message={graph.error} />
        <button type="button" onClick={graph.retry}>
          다시 읽기
        </button>
      </>
    )
  }
  return (
    <LineChart
      data={data}
      lines={graph.data.lines}
      percent={percent}
      plain={!percent}
      syncKey={OVERLAY_SYNC_KEY}
      zoom={zoom}
      onZoomChange={onScale}
    />
  )
}

// 장비 지표 하나. 장비마다 값을 받는다. 가로축과 확대는 부하 그래프와 같은 상태를 쓴다.
function DeviceMetricGraph({
  runId,
  metric,
  lines,
  intervalSec,
  range,
  zoom,
  onScale,
}: {
  runId: number
  metric: string
  lines: { name: string; index: number; gaps: Gap[] }[]
  intervalSec: number
  range: Range
  zoom: Range | null
  onScale: (min: number, max: number) => void
}) {
  const graph: FetchState<GraphData> = useFetch(`overlay-device:${runId}:${metric}`, async (signal) => {
    const inputs = []
    for (const line of lines) {
      const list = await api.getSamples(runId, line.name, metric, undefined, signal)
      inputs.push({ name: line.name, index: line.index, intervalSec, gaps: line.gaps, rows: list.samples })
    }
    return buildGraphData(inputs)
  })
  const data = useMemo(() => (graph.data ? padToRange(graph.data.data, range) : null), [graph.data, range])
  if (graph.loading) {
    return <p>그래프 데이터를 불러오는 중입니다.</p>
  }
  if (graph.data === null || data === null) {
    return (
      <>
        <ErrorText message={graph.error} />
        <button type="button" onClick={graph.retry}>
          다시 읽기
        </button>
      </>
    )
  }
  const chartLines: ChartLine[] = graph.data.lines
  return (
    <LineChart
      data={data}
      lines={chartLines}
      bands={graph.data.bands}
      percent={metric.endsWith('_percent')}
      plain={false}
      syncKey={OVERLAY_SYNC_KEY}
      zoom={zoom}
      onZoomChange={onScale}
    />
  )
}

// 겹쳐 보기: 위에 부하 지표, 아래에 장비 지표. 고른 것만 그린다.
// 모든 그래프는 같은 가로축과 같은 확대 상태를 쓴다. 한 그래프에서 확대하면 나머지도 따라간다.
// 두 번 누르면 측정 전체 구간으로 돌아온다. 값이 없는 지표와 구역은 그리지 않는다.
export function LoadOverlay({
  info,
  loadTarget,
  loadGaps,
  deviceTargets,
  stats,
}: {
  info: RunInfo
  loadTarget: RunTarget | undefined
  loadGaps: Gap[]
  deviceTargets: RunTarget[]
  stats: FetchState<RunStats>
}) {
  const [zoom, setZoom] = useState<Range | null>(null)
  const [loadChoice, setLoadChoice] = useState<string[] | null>(null)
  const [deviceChoice, setDeviceChoice] = useState<string[] | null>(null)
  const measured = useMemo(
    () => sharedRange(seconds(info.started_at), seconds(info.ended_at)),
    [info.started_at, info.ended_at],
  )
  const devices = deviceTargets.filter((target) => target.kind === 'windows' || target.kind === 'linux')
  const byName = new Map((stats.data?.targets ?? []).map((item) => [item.name, item]))
  const plan = overlayPlan({
    loadMetrics: availableLoadMetrics(stats.data, loadTarget?.name ?? null),
    deviceMetrics: availableDeviceMetrics(stats.data, devices.map((target) => target.name)),
    hasDevices: devices.length > 0,
  })
  const loadPicks = (loadChoice ?? defaultPicks(plan.loadPicks, ['load_requests_per_sec', 'load_response_avg_ms'])).filter((metric) =>
    plan.loadPicks.includes(metric),
  )
  const devicePicks = (deviceChoice ?? defaultPicks(plan.devicePicks, ['cpu_percent', 'mem_percent'])).filter((metric) =>
    plan.devicePicks.includes(metric),
  )

  // 확대 상태를 공유한다. 측정 전체 구간과 같으면 확대가 아니다. 같은 값을 다시 받으면 바꾸지 않는다.
  const onScale = useCallback(
    (min: number, max: number) => {
      const next = zoomOf(min, max, measured)
      setZoom((previous) => (sameRange(previous, next) ? previous : next))
    },
    [measured],
  )
  const toggle = (list: string[], setter: (next: string[]) => void, metric: string) =>
    setter(list.includes(metric) ? list.filter((item) => item !== metric) : [...list, metric])

  if (stats.loading) {
    return <p>그래프를 준비하는 중입니다.</p>
  }
  if (!plan.showLoad && !plan.showDevices) {
    return null // 그릴 값이 없다
  }

  return (
    <section className="section">
      <h2>{plan.title}</h2>
      <p className="note">
        부하 그래프의 통계는 "초마다 구한 값"입니다. 전체 요청의 95백분위는 위의 결과 표를 보세요. 끌어서 확대, 두 번 눌러 되돌리기
        (모든 그래프가 함께 움직이고 같은 시각을 가리킵니다).
      </p>
      <div className="form-grid">
        {plan.showLoad && (
          <>
            <span>부하 지표</span>
            <fieldset className="device-picks">
              <legend className="sr-only">그릴 부하 지표</legend>
              {LOAD_GRAPH_METRICS.filter((item) => plan.loadPicks.includes(item.metric)).map(({ metric, label }) => (
                <label key={metric} className="check">
                  <input type="checkbox" checked={loadPicks.includes(metric)} onChange={() => toggle(loadPicks, (next) => setLoadChoice(next), metric)} />{' '}
                  {label}
                </label>
              ))}
            </fieldset>
          </>
        )}
        {plan.showDevices && (
          <>
            <span>장비 지표</span>
            <fieldset className="device-picks">
              <legend className="sr-only">그릴 장비 지표</legend>
              {plan.devicePicks.map((metric) => (
                <label key={metric} className="check">
                  <input type="checkbox" checked={devicePicks.includes(metric)} onChange={() => toggle(devicePicks, (next) => setDeviceChoice(next), metric)} />{' '}
                  {metricLabel(metric)}
                </label>
              ))}
            </fieldset>
          </>
        )}
      </div>

      {measured === undefined && <p className="note">측정 시각이 없어 그래프를 그리지 않습니다.</p>}
      {measured !== undefined && plan.showLoad && loadTarget !== undefined &&
        LOAD_GRAPH_METRICS.filter(({ metric }) => loadPicks.includes(metric)).map(({ metric, label, percent }) => (
          <div key={metric} className="section-gap">
            <h3>{label}</h3>
            <LoadMetricGraph
              runId={info.id}
              target={loadTarget.name}
              metric={metric}
              percent={percent}
              gaps={loadGaps}
              range={measured}
              zoom={zoom}
              onScale={onScale}
            />
          </div>
        ))}
      {measured !== undefined && plan.showDevices &&
        WINDOWS_METRICS.filter((metric) => devicePicks.includes(metric)).map((metric) => {
          const lines = devices
            .filter((target) => byName.get(target.name)?.metrics[metric] !== undefined)
            .map((target) => ({
              name: target.name,
              index: info.targets.indexOf(target),
              gaps: byName.get(target.name)?.gaps ?? [],
            }))
          if (lines.length === 0) {
            return null
          }
          return (
            <div key={metric} className="section-gap">
              <h3>{metricLabel(metric)}</h3>
              <DeviceMetricGraph
                runId={info.id}
                metric={metric}
                lines={lines}
                intervalSec={info.interval_sec}
                range={measured}
                zoom={zoom}
                onScale={onScale}
              />
            </div>
          )
        })}
    </section>
  )
}
