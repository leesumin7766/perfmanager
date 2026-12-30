import { api, type RunInfo, type RunStats, type RunTarget } from '../api'
import { LineChart, type BandLegendItem } from './Chart'
import { ErrorText } from './common'
import { Alert, Skeleton, Tip } from './ui'
import { metricLabel, parseLocalTime } from '../format'
import { limitOf } from '../diagnosis'
import { isDevice } from '../kinds'
import { useFetch, type FetchState } from '../hooks'
import { buildGraphData, hasMixedMemory, lineStyle, WINDOWS_METRICS, type Band, type Gap, type GraphData, type GraphInput } from '../series'
import { requestSpans, withAlpha } from '../llm'
import type { LlmAnswer } from '../api'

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
  llmBands,
  legend,
}: {
  runId: number
  metric: string
  intervalSec: number
  range: [number, number] | undefined
  lines: MetricLine[]
  llmBands: Band[]
  legend: BandLegendItem[]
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
    return <Skeleton lines={4} />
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
      bands={[...graph.data.bands, ...llmBands]}
      bandLegend={legend}
      percent={metric.endsWith('_percent')}
      range={range}
      threshold={limitOf(metric)}
    />
  )
}

// 결과 그래프. 지표마다 하나씩, 값이 있는 장비만 선으로 그린다. perfmanager 자체 사용량은 그래프에 넣지 않는다.
// answers가 있으면(LLM 측정) 완료한 요청 구간을 옅은 배경으로 겹친다. 모델마다 색 하나이고 범례가 있다.
export function ResultGraphs({
  info,
  targets,
  stats,
  answers = null,
  models = [],
}: {
  info: RunInfo
  targets: RunTarget[]
  stats: FetchState<RunStats>
  answers?: LlmAnswer[] | null
  models?: string[]
}) {
  if (stats.loading) {
    return <Skeleton lines={4} />
  }
  if (stats.data === null) {
    return (
      <Alert
        tone="bad"
        title={stats.error ?? '통계를 읽지 못해 그래프를 그리지 않았습니다.'}
        actions={
          <button type="button" onClick={stats.retry}>
            다시 읽기
          </button>
        }
      />
    )
  }
  const byName = new Map(stats.data.targets.map((target) => [target.name, target]))
  const started = seconds(info.started_at)
  const ended = seconds(info.ended_at)
  const range: [number, number] | undefined =
    started !== null && ended !== null && ended > started ? [started, ended] : undefined
  // 장비 선이 먼저 쓰는 색 다음부터 LLM 모델 색을 쓴다. 같은 색이 겹쳐 보이지 않게 장비 수만큼 건너뛴다.
  const deviceCount = targets.filter((target) => isDevice(target.kind)).length
  const hasLinux = targets.some((target) => target.kind === 'linux')
  const colorOf = (name: string) => lineStyle(deviceCount + Math.max(0, models.indexOf(name))).stroke
  const llmBands: Band[] = requestSpans(answers ?? []).map((span) => ({
    start: span.start,
    end: span.end,
    color: withAlpha(colorOf(span.target), 0.18),
    label: span.target,
  }))
  const legend: BandLegendItem[] = models.map((name) => ({ label: name, color: withAlpha(colorOf(name), 0.4) }))
  const mixedMemory = hasMixedMemory(
    targets.map((target) => ({ kind: target.kind, hasMemory: byName.get(target.name)?.metrics['mem_percent'] !== undefined })),
  )

  return (
    <>
      {WINDOWS_METRICS.map((metric) => {
        const graphTargets = targets.filter(
          (target) =>
            target.kind !== 'self' && target.kind !== 'llm' && byName.get(target.name)?.metrics[metric] !== undefined,
        )
        if (graphTargets.length === 0) {
          return null
        }
        return (
          <section key={metric} className="card card-pad">
            <h2>
              {metricLabel(metric)}{' '}
              {metric.startsWith('net_') && hasLinux && <Tip label={metricLabel(metric)}>Linux는 측정하지 않습니다.</Tip>}
              {metric === 'mem_percent' && mixedMemory && <Tip label="메모리">메모리를 세는 기준이 장비마다 달라 그대로 견주기 어렵습니다.</Tip>}
            </h2>
            <MetricGraph
              runId={info.id}
              metric={metric}
              intervalSec={info.interval_sec}
              range={range}
              llmBands={llmBands}
              legend={legend}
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
