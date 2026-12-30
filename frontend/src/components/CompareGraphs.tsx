import { api, type RunInfo, type RunStats } from '../api'
import { LineChart } from './Chart'
import { Skeleton, Tip } from './ui'
import { ErrorText } from './common'
import { metricLabel, parseLocalTime, targetLabel } from '../format'
import { useFetch, type FetchState } from '../hooks'
import { buildGraphData, LOAD_COMPARE_GRAPH_METRICS, metricsFor, WINDOWS_METRICS, type Gap, type GraphData, type GraphInput } from '../series'
import { loadTargetName } from '../load'
import { limitOf } from '../diagnosis'

// 비교 그래프는 장비마다 따로 있으므로 색은 고정이다. 기준은 실선, 비교는 점선.
const BASE_STROKE = '#0072B2'
const OTHER_STROKE = '#D55E00'
const OTHER_DASH = [6, 4]

export type CompareSideData = { run: RunInfo; stats: RunStats }
export type GraphKey = { kind: string; name: string; index: number }

type SideSpec = { run: RunInfo; name: string; gaps: Gap[]; intervalSec: number } // 부하 대상은 1초 기준이다

function startSeconds(run: RunInfo): number {
  return (parseLocalTime(run.started_at ?? '')?.getTime() ?? 0) / 1000
}

// 대상을 찾는다. 장비는 이름과 종류가 같아야 한다. 부하 대상은 측정마다 하나이므로 이름과 관계없이 그 측정의 부하 대상을 쓴다.
// 없으면 null. 찾은 대상의 이름도 함께 돌려준다(값을 가져올 때 쓴다).
function targetOf(side: CompareSideData, key: GraphKey): { name: string; metrics: RunStats['targets'][number]['metrics']; gaps: Gap[] } | null {
  const name = key.kind === 'load' ? loadTargetName(side.run) : key.name
  if (name === null || !side.run.targets.some((target) => target.name === name && target.kind === key.kind)) {
    return null
  }
  const stat = side.stats.targets.find((target) => target.name === name)
  return { name, metrics: stat?.metrics ?? {}, gaps: stat?.gaps ?? [] }
}

// 부하 대상은 측정 간격과 관계없이 1초 기준이다. 장비는 측정 간격이다.
function intervalOf(run: RunInfo, key: GraphKey): number {
  return key.kind === 'load' ? 1 : run.interval_sec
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
  linux,
}: {
  linux: boolean // 이 줄이 Linux 장비이면 네트워크를 재지 않는다는 안내를 붙인다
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
          intervalSec: base.intervalSec,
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
          intervalSec: other.intervalSec,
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
    <section className="card card-pad">
      <h2>
        {metricLabel(metric)} · {label} {metric.startsWith('net_') && linux && <Tip label={metricLabel(metric)}>Linux는 측정하지 않습니다.</Tip>}
      </h2>
      {graph.loading && <Skeleton lines={4} />}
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
          threshold={limitOf(metric)}
        />
      )}
      {!base && <p className="muted">{labels[0]}: 값 없음</p>}
      {!other && <p className="muted">{labels[1]}: 값 없음</p>}
      {base && other && base.gaps.length + other.gaps.length > 0 && <p className="muted">측정 공백: {gapText}</p>}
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
      {[...WINDOWS_METRICS, ...LOAD_COMPARE_GRAPH_METRICS].map((metric) =>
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
              base={hasBase && inBase ? { run: base.run, name: inBase.name, gaps: inBase.gaps, intervalSec: intervalOf(base.run, key) } : null}
              other={hasOther && inOther ? { run: other.run, name: inOther.name, gaps: inOther.gaps, intervalSec: intervalOf(other.run, key) } : null}
              range={range}
              labels={labels}
              linux={key.kind === 'linux'}
            />
          )
        }),
      )}
    </>
  )
}
