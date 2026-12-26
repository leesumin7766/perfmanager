import { api, type RunInfo, type RunStats, type RunTarget } from '../api'
import { LineChart } from './Chart'
import { ErrorText } from './common'
import { metricLabel, parseLocalTime } from '../format'
import { useFetch, type FetchState } from '../hooks'
import { buildGraphData, hasMixedMemory, WINDOWS_METRICS, type Gap, type GraphData, type GraphInput } from '../series'

function seconds(text: string | null): number | null {
  const moment = text ? parseLocalTime(text) : null
  return moment ? moment.getTime() / 1000 : null
}

type MetricLine = { name: string; index: number; gaps: Gap[] }

// 지표 하나의 그래프. 장비마다 값을 따로 받고, 실패하면 이 그래프만 오류와 다시 읽기를 보인다.
function MetricGraph({
  runId,
  metric,
  intervalSec,
  range,
  lines,
}: {
  runId: number
  metric: string
  intervalSec: number
  range: [number, number] | undefined
  lines: MetricLine[]
}) {
  const graph: FetchState<GraphData> = useFetch(`graph:${runId}:${metric}`, async (signal) => {
    const inputs: GraphInput[] = []
    for (const line of lines) {
      const list = await api.getSamples(runId, line.name, metric, undefined, signal)
      inputs.push({ name: line.name, index: line.index, intervalSec, gaps: line.gaps, rows: list.samples })
    }
    return buildGraphData(inputs)
  })
  if (graph.loading) {
    return <p>그래프 데이터를 불러오는 중입니다.</p>
  }
  if (graph.data === null) {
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
      data={graph.data.data}
      lines={graph.data.lines}
      bands={graph.data.bands}
      percent={metric.endsWith('_percent')}
      range={range}
    />
  )
}

// 결과 그래프. 지표마다 하나씩, 값이 있는 장비만 선으로 그린다. perfmanager 자체 사용량은 그래프에 넣지 않는다.
export function ResultGraphs({
  info,
  targets,
  stats,
}: {
  info: RunInfo
  targets: RunTarget[]
  stats: FetchState<RunStats>
}) {
  if (stats.loading) {
    return <p>그래프를 준비하는 중입니다.</p>
  }
  if (stats.data === null) {
    return <p>통계를 읽지 못해 그래프를 그리지 않았습니다. 통계의 다시 읽기를 누르세요.</p>
  }
  const byName = new Map(stats.data.targets.map((target) => [target.name, target]))
  const started = seconds(info.started_at)
  const ended = seconds(info.ended_at)
  const range: [number, number] | undefined =
    started !== null && ended !== null && ended > started ? [started, ended] : undefined
  const mixedMemory = hasMixedMemory(
    targets.map((target) => ({ kind: target.kind, hasMemory: byName.get(target.name)?.metrics['mem_percent'] !== undefined })),
  )

  return (
    <>
      {WINDOWS_METRICS.map((metric) => {
        const graphTargets = targets.filter(
          (target) => target.kind !== 'self' && byName.get(target.name)?.metrics[metric] !== undefined,
        )
        if (graphTargets.length === 0) {
          return null
        }
        return (
          <section key={metric} className="section">
            <h2>{metricLabel(metric)}</h2>
            {metric.startsWith('net_') && <p className="note">Linux는 측정하지 않습니다.</p>}
            {metric === 'mem_percent' && mixedMemory && <p className="note">메모리는 Windows와 Linux의 계산 기준이 달라 직접 비교할 때 주의하세요.</p>}
            <MetricGraph
              runId={info.id}
              metric={metric}
              intervalSec={info.interval_sec}
              range={range}
              lines={graphTargets.map((target) => ({
                name: target.name,
                index: targets.indexOf(target),
                gaps: byName.get(target.name)?.gaps ?? [],
              }))}
            />
          </section>
        )
      })}
    </>
  )
}
