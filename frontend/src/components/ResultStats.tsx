import type { RunStats, RunTarget } from '../api'
import { ErrorText } from './common'
import { formatDuration, formatMetricValue, metricLabel, shortUntilText, targetLabel } from '../format'
import { hasMixedMemory, metricsFor } from '../series'
import type { FetchState } from '../hooks'
import { Skeleton, Tip } from './ui'

// 통계 표와 측정 공백 표. 값은 서버 통계를 그대로 쓰고 여기서 다시 계산하지 않는다.
export function ResultStats({ targets, stats }: { targets: RunTarget[]; stats: FetchState<RunStats> }) {
  if (stats.loading) {
    return <Skeleton lines={4} />
  }
  if (stats.data === null) {
    return (
      <section className="stack">
        <ErrorText message={stats.error} />
        <button type="button" onClick={stats.retry}>
          다시 읽기
        </button>
      </section>
    )
  }
  const byName = new Map(stats.data.targets.map((target) => [target.name, target]))
  const gapRows = targets.flatMap((target) => (byName.get(target.name)?.gaps ?? []).map((gap) => ({ target, gap })))
  const mixedMemory = hasMixedMemory(
    targets.map((target) => ({ kind: target.kind, hasMemory: byName.get(target.name)?.metrics['mem_percent'] !== undefined })),
  )

  return (
    <>
      <section className="card">
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th scope="col">장비</th>
                <th scope="col">
                  지표 {mixedMemory && <Tip label="메모리 기준">메모리를 세는 기준이 장비마다 달라 그대로 견주기 어렵습니다.</Tip>}
                </th>
                <th scope="col" className="num">평균</th>
                <th scope="col" className="num">최대</th>
                <th scope="col" className="num">95백분위</th>
                <th scope="col" className="num">값 개수</th>
              </tr>
            </thead>
            <tbody>
              {targets.flatMap((target) =>
                metricsFor(target.kind).map((metric, index) => {
                  const summary = byName.get(target.name)?.metrics[metric]
                  return (
                    <tr key={`${target.name}:${metric}`}>
                      <td>
                        {index === 0 ? targetLabel(target) : <span className="sr-only">{targetLabel(target)}</span>}
                        {index === 0 && byName.get(target.name)?.last_at && (
                          <span className="cell-sub">마지막 값 {byName.get(target.name)?.last_at?.slice(11)}</span>
                        )}
                        {index === 0 && target.kind === 'self' && (
                          <>
                            {' '}
                            <Tip label="perfmanager 자체 사용량">perfmanager 프로세스만 센 값입니다. typeperf는 넣지 않습니다.</Tip>
                          </>
                        )}
                      </td>
                      <td>{metricLabel(metric)}</td>
                      <td className="num">
                        {formatMetricValue(metric, summary?.avg)}
                        {byName.get(target.name)?.short_until_sec != null && (
                          <span className="cell-sub">{shortUntilText(byName.get(target.name)?.short_until_sec ?? 0)}</span>
                        )}
                      </td>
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
      </section>

      {gapRows.length > 0 && (
        <section className="stack">
          <h2>측정 공백</h2>
          <div className="card">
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
                {gapRows.map((row, index) => (
                  <tr key={`${row.target.name}:${index}`}>
                    <td className="long">{targetLabel(row.target)}</td>
                    <td>{row.gap.start}</td>
                    <td>{row.gap.end}</td>
                    <td>{formatDuration(row.gap.seconds)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          </div>
        </section>
      )}
    </>
  )
}
