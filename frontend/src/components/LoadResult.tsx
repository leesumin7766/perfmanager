import { useState } from 'react'
import { type LoadName, type LoadResult as LoadResultData, type RunInfo, type RunStats, type RunTarget } from '../api'
import { ErrorText } from './common'
import { formatLoadField } from '../format'
import { ariaSort, limitNames, nextSort, simpleText, sortRows, type SortState } from '../load'
import type { FetchState } from '../hooks'
import { LoadOverlay } from './LoadOverlay'

// 요청 이름별 표의 열. 값이 없으면 "-"이고, 정렬하면 항상 뒤에 간다.
const NAME_COLUMNS: { key: keyof LoadName & string; label: string }[] = [
  { key: 'name', label: '요청 이름' },
  { key: 'count', label: '요청 수' },
  { key: 'failed', label: '실패 수' },
  { key: 'failure_percent', label: '실패율(%)' },
  { key: 'rps', label: '초당 요청 수' },
  { key: 'avg', label: '평균(ms)' },
  { key: 'median', label: '중앙값(ms)' },
  { key: 'p95', label: '95백분위(ms)' },
  { key: 'p99', label: '99백분위(ms)' },
  { key: 'max', label: '최대(ms)' },
]

const SUMMARY_ROWS: { key: keyof LoadResultData['overall']; label: string }[] = [
  { key: 'count', label: '요청 수' },
  { key: 'failed', label: '실패 수' },
  { key: 'failure_percent', label: '실패율(%)' },
  { key: 'rps', label: '초당 요청 수(건/초)' },
  { key: 'avg', label: '평균 응답 시간(ms)' },
  { key: 'p95', label: '95백분위 응답 시간(ms)' },
  { key: 'p99', label: '99백분위 응답 시간(ms)' },
  { key: 'max', label: '최대 응답 시간(ms)' },
]

function cellValue(row: LoadName, key: string): string | number | null {
  if (key === 'name') {
    return row.name
  }
  const value = row[key as keyof LoadName]
  return typeof value === 'number' ? value : null
}

// 부하 측정의 결과 화면: 전체 요약, 안내, 요청 이름별 표, 겹쳐 보기 그래프.
// 값은 job_result의 것이다. 여기서는 정렬과 표시만 한다.
export function LoadResult({
  info,
  loadTarget,
  deviceTargets,
  stats,
}: {
  info: RunInfo
  loadTarget: RunTarget | undefined
  deviceTargets: RunTarget[]
  stats: FetchState<RunStats>
}) {
  const [sort, setSort] = useState<SortState>(null)
  const [showAllNames, setShowAllNames] = useState(false)
  const result = info.job_result ?? null
  const tool = info.job?.tool ?? result?.tool ?? ''
  const loadGaps = stats.data?.targets.find((item) => item.name === loadTarget?.name)?.gaps ?? []
  // 정렬하지 않으면 측정에서 나온 순서다. 정렬은 전체를 대상으로 한 뒤에 자른다. 빈 값은 항상 뒤에 간다.
  const sortedNames =
    result === null || sort === null ? (result?.names ?? []) : sortRows(result.names, (row) => cellValue(row, sort.key), sort.dir)
  const { shown: orderedNames, hidden } = limitNames(sortedNames, showAllNames)

  return (
    <>
    <section className="section">
      <h2>부하 결과</h2>
      {info.job?.simple && <p>시험 조건: {simpleText(info.job.simple)}</p>}
      {tool === 'jmeter' && !info.job?.simple && <p className="note">Transaction Controller를 쓰면 묶음도 요청으로 셉니다.</p>}
      {result?.threshold_failed && (
        <div className="notice">k6의 설정한 기준(thresholds)을 만족하지 못했습니다. 측정은 실패가 아닙니다.</div>
      )}
      {result !== null && result.late_samples > 0 && (
        <div className="notice">
          저장한 뒤에 늦게 온 결과 {result.late_samples}개는 초별 값에는 들어가지 않았고, 전체 결과에는 포함했습니다.
        </div>
      )}
      {result !== null && result.unpaired_requests > 0 && (
        <div className="notice">짝이 맞지 않아 세지 못한 요청 {result.unpaired_requests}개가 있습니다.</div>
      )}
      {result === null ? (
        <p className="note">요청 결과가 없습니다. 측정이 실패했거나 요청이 하나도 없었습니다.</p>
      ) : (
        <>
          <div className="table-wrap section-gap">
            <table className="narrow">
              <caption className="sr-only">전체 결과</caption>
              <thead>
                <tr>
                  <th scope="col">항목</th>
                  <th scope="col" className="num">값</th>
                </tr>
              </thead>
              <tbody>
                {SUMMARY_ROWS.map(({ key, label }) => (
                  <tr key={key}>
                    <td>{label}</td>
                    <td className="num">{formatLoadField(key, result.overall[key])}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <h3 className="section-gap">요청 이름별</h3>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  {NAME_COLUMNS.map(({ key, label }) => (
                    <th key={key} scope="col" aria-sort={ariaSort(sort, key)} className={key === 'name' ? undefined : 'num'}>
                      <button type="button" className="sort-button" onClick={() => setSort(nextSort(sort, key))}>
                        {label}
                        {sort?.key === key ? (
                          <span aria-hidden="true"> {sort.dir === 'asc' ? '▲' : '▼'}</span>
                        ) : (
                          <span className="sort-hint" aria-hidden="true"> ↕</span>
                        )}
                      </button>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {orderedNames.map((row) => (
                  <tr key={row.name}>
                    {NAME_COLUMNS.map(({ key }) => (
                      <td key={key} className={key === 'name' ? undefined : 'num'}>
                        {key === 'name' ? row.name : formatLoadField(key, row[key as keyof LoadName] as number | null)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {hidden > 0 && (
            <button type="button" className="section-gap" onClick={() => setShowAllNames(true)}>
              모두 보기({sortedNames.length}개)
            </button>
          )}
        </>
      )}
      <ErrorText message={stats.error} />
    </section>
    {/* 겹쳐 보기는 결과 구역과 나란한 별개의 구역이다 */}
    <LoadOverlay info={info} loadTarget={loadTarget} loadGaps={loadGaps} deviceTargets={deviceTargets} stats={stats} />
    </>
  )
}
