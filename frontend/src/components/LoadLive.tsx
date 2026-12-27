import { type RunInfo } from '../api'
import { LineChart } from './Chart'
import { ErrorText } from './common'
import { metricLabel } from '../format'
import { LIVE_LOAD_METRICS } from '../load'
import { joinLines, toLine } from '../series'
import { useLoadSeries } from './useLoadSeries'


// 진행 중 화면: 부하 지표 그래프. 가로축은 시각이고 값은 약 3초 늦다.
export function LoadLive({ info }: { info: RunInfo }) {
  const target = info.targets.find((item) => item.kind === 'load')
  const { series, error } = useLoadSeries(info.id, target?.name ?? '', target !== undefined)
  return (
    <section className="section">
      <h2>부하 지표(진행 중)</h2>
      <p className="note">값은 약 3초 늦게 나옵니다. 아래 그래프는 측정이 끝나면 결과 화면에서 장비 그래프와 함께 볼 수 있습니다.</p>
      <ErrorText message={error} />
      {target === undefined && <p className="note">부하 대상이 아직 없습니다.</p>}
      {LIVE_LOAD_METRICS.map(({ metric, label, percent }) => {
        const points = series[metric] ?? []
        if (points.length === 0) {
          return null
        }
        const data = joinLines([toLine(points, 1)])
        return (
          <div key={metric} className="section-gap">
            <h3>{label}</h3>
            <LineChart
              data={data}
              lines={[{ label: target?.name ?? metricLabel(metric), index: 0 }]}
              percent={percent}
              plain={!percent}
            />
          </div>
        )
      })}
    </section>
  )
}
