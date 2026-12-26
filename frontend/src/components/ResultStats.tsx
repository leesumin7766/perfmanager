import type { RunStats, RunTarget } from '../api'
import { ErrorText } from './common'
import { formatDuration, formatMetricValue, metricLabel, targetLabel } from '../format'
import { hasMixedMemory, metricsFor } from '../series'
import type { FetchState } from '../hooks'

// 통계 표와 측정 공백 표. 값은 서버 통계를 그대로 쓰고 여기서 다시 계산하지 않는다.
export function ResultStats({ targets, stats }: { targets: RunTarget[]; stats: FetchState<RunStats> }) {
  if (stats.loading) {
    return (
      <section className="section">
        <h2>통계</h2>
        <p>통계를 불러오는 중입니다.</p>
      </section>
    )
  }
  if (stats.data === null) {
    return (
      <section className="section">
        <h2>통계</h2>
        <ErrorText message={stats.error} />
        <button type="button" onClick={stats.retry}>
          다시 읽기
        </button>
      </section>
    )
  }
  const byName = new Map(stats.data.targets.map((target) => [target.name, target]))
  const kinds = new Set(targets.map((target) => target.kind))
  const gapRows = targets.flatMap((target) => (byName.get(target.name)?.gaps ?? []).map((gap) => ({ target, gap })))
  const mixedMemory = hasMixedMemory(
    targets.map((target) => ({ kind: target.kind, hasMemory: byName.get(target.name)?.metrics['mem_percent'] !== undefined })),
  )

  return (
    <>
      <section className="section">
        <h2>통계</h2>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th scope="col">장비</th>
                <th scope="col">지표</th>
                <th scope="col" className="num">평균</th>
                <th scope="col" className="num">최대</th>
                <th scope="col" className="num">95백분위</th>
                <th scope="col" className="num">값 개수</th>
              </tr>
            </thead>
            <tbody>
              {targets.flatMap((target) =>
                metricsFor(target.kind).map((metric) => {
                  const summary = byName.get(target.name)?.metrics[metric]
                  return (
                    <tr key={`${target.name}:${metric}`}>
                      <td>{targetLabel(target)}</td>
                      <td>{metricLabel(metric)}</td>
                      <td className="num">{formatMetricValue(metric, summary?.avg)}</td>
                      <td className="num">{formatMetricValue(metric, summary?.max)}</td>
                      <td className="num">{formatMetricValue(metric, summary?.p95)}</td>
                      <td className="num">{summary ? String(summary.count) : '-'}</td>
                    </tr>
                  )
                }),
              )}
            </tbody>
          </table>
        </div>
        {kinds.has('self') && (
          <p className="note">perfmanager 자체 사용량은 perfmanager 프로세스만 센 값입니다. typeperf의 사용량은 포함하지 않습니다.</p>
        )}
        {mixedMemory && <p className="note">메모리는 Windows와 Linux의 계산 기준이 달라 직접 비교할 때 주의하세요.</p>}
      </section>

      <section className="section">
        <h2>측정 공백</h2>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th scope="col">장비</th>
                <th scope="col">시작</th>
                <th scope="col">끝</th>
                <th scope="col">길이</th>
              </tr>
            </thead>
            <tbody>
              {gapRows.length === 0 ? (
                <tr>
                  <td colSpan={4}>없음</td>
                </tr>
              ) : (
                gapRows.map((row, index) => (
                  <tr key={`${row.target.name}:${index}`}>
                    <td>{targetLabel(row.target)}</td>
                    <td>{row.gap.start}</td>
                    <td>{row.gap.end}</td>
                    <td>{formatDuration(row.gap.seconds)}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>
    </>
  )
}
