import { api, type RunInfo, type RunStats } from '../api'
import { LineChart } from './Chart'
import { ErrorText } from './common'
import { metricLabel, parseLocalTime, targetLabel } from '../format'
import { useFetch, type FetchState } from '../hooks'
import { buildGraphData, metricsFor, WINDOWS_METRICS, type Gap, type GraphData, type GraphInput } from '../series'

// 비교 그래프는 장비마다 따로 있으므로 색은 고정이다. 기준은 실선, 비교는 점선.
export const BASE_STROKE = '#0072B2'
export const OTHER_STROKE = '#D55E00'
const OTHER_DASH = [6, 4]

export type CompareSideData = { run: RunInfo; stats: RunStats }
export type GraphKey = { kind: string; name: string; index: number }

type SideSpec = { run: RunInfo; name: string; gaps: Gap[] }

function startSeconds(run: RunInfo): number {
  return (parseLocalTime(run.started_at ?? '')?.getTime() ?? 0) / 1000
}

// 장비 이름과 종류가 같은 대상을 찾는다. 없으면 null
function targetOf(side: CompareSideData, key: GraphKey): { metrics: RunStats['targets'][number]['metrics']; gaps: Gap[] } | null {
  if (!side.run.targets.some((target) => target.name === key.name && target.kind === key.kind)) {
    return null
  }
  const stat = side.stats.targets.find((target) => target.name === key.name)
  return { metrics: stat?.metrics ?? {}, gaps: stat?.gaps ?? [] }
}

// 범례는 이름이 같든 다르든 항상 "기준 (이름)", "비교 (이름)"이다.
function legendLabels(base: RunInfo, other: RunInfo): [string, string] {
  return [`기준 (${base.name})`, `비교 (${other.name})`]
}

// 지표 하나, 장비 하나의 비교 그래프. 가로축은 각 측정이 시작한 뒤 지난 시간이다.
function CompareGraph({
  metric,
  label,
  index,
  base,
  other,
  range,
  labels,
}: {
  metric: string
  label: string
  index: number
  base: SideSpec | null
  other: SideSpec | null
  range: [number, number] | undefined
  labels: [string, string]
}) {
  const graph: FetchState<GraphData> = useFetch(
    `compare:${base?.run.id ?? 'x'}:${other?.run.id ?? 'x'}:${metric}:${label}`,
    async (signal) => {
      const inputs: GraphInput[] = []
      if (base) {
        const list = await api.getSamples(base.run.id, base.name, metric, undefined, signal)
        inputs.push({
          name: labels[0],
          index,
          intervalSec: base.run.interval_sec,
          gaps: base.gaps,
          rows: list.samples,
          origin: startSeconds(base.run),
          stroke: BASE_STROKE,
          dash: [],
        })
      }
      if (other) {
        const list = await api.getSamples(other.run.id, other.name, metric, undefined, signal)
        inputs.push({
          name: labels[1],
          index,
          intervalSec: other.run.interval_sec,
          gaps: other.gaps,
          rows: list.samples,
          origin: startSeconds(other.run),
          stroke: OTHER_STROKE,
          dash: OTHER_DASH,
        })
      }
      return buildGraphData(inputs)
    },
  )

  const gapText = [
    base ? `기준 ${base.gaps.length}건` : null,
    other ? `비교 ${other.gaps.length}건` : null,
  ].filter((text) => text !== null).join(', ')

  return (
    <section className="section">
      <h2>
        {metricLabel(metric)} · {label}
      </h2>
      {metric.startsWith('net_') && <p className="note">Linux는 측정하지 않습니다.</p>}
      {graph.loading && <p>그래프 데이터를 불러오는 중입니다.</p>}
      {!graph.loading && graph.data === null && (
        <>
          <ErrorText message={graph.error} />
          <button type="button" onClick={graph.retry}>
            다시 읽기
          </button>
        </>
      )}
      {graph.data !== null && (
        <LineChart
          data={graph.data.data}
          lines={graph.data.lines}
          percent={metric.endsWith('_percent')}
          range={range}
          xMode="elapsed"
        />
      )}
      {!base && <p className="note">{labels[0]}: 값 없음</p>}
      {!other && <p className="note">{labels[1]}: 값 없음</p>}
      {base && other && <p className="note">측정 공백: {gapText}</p>}
    </section>
  )
}

// 비교 그래프: 장비와 지표마다 하나. 한쪽에만 값이 있으면 없는 쪽은 "값 없음"으로 적는다.
export function CompareGraphs({
  base,
  other,
  keys,
  range,
}: {
  base: CompareSideData
  other: CompareSideData
  keys: GraphKey[]
  range: [number, number] | undefined
}) {
  const labels = legendLabels(base.run, other.run)
  return (
    <>
      {WINDOWS_METRICS.map((metric) =>
        keys.map((key) => {
          if (!metricsFor(key.kind).includes(metric)) {
            return null
          }
          const inBase = targetOf(base, key)
          const inOther = targetOf(other, key)
          const hasBase = inBase !== null && inBase.metrics[metric] !== undefined
          const hasOther = inOther !== null && inOther.metrics[metric] !== undefined
          if (!hasBase && !hasOther) {
            return null
          }
          return (
            <CompareGraph
              key={`${metric}:${key.kind}:${key.name}`}
              metric={metric}
              label={targetLabel(key)}
              index={key.index}
              base={hasBase ? { run: base.run, name: key.name, gaps: inBase?.gaps ?? [] } : null}
              other={hasOther ? { run: other.run, name: key.name, gaps: inOther?.gaps ?? [] } : null}
              range={range}
              labels={labels}
            />
          )
        }),
      )}
    </>
  )
}
