import { useState } from 'react'
import { type LoadResult as LoadResultData, type LoadSummary, type RunInfo, type RunStats, type RunTarget } from '../api'
import { ErrorText } from './common'
import { formatLoadField } from '../format'
import {
  ariaSort,
  codesText,
  isMixedOldResult,
  limitNames,
  MIXED_NOTE,
  nextSort,
  simpleText,
  sortRows,
  type SortState,
} from '../load'
import type { FetchState } from '../hooks'
import { LoadOverlay } from './LoadOverlay'

// 표의 한 행. 묶음과 요청 이름 표가 같은 모양을 쓴다. 실패 코드는 요청 이름에만 있다.
type StatRow = LoadSummary & { name: string; codes?: { code: string; count: number }[] }

const FIELD_COLUMNS: { key: keyof LoadSummary; label: string }[] = [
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

function cellValue(row: StatRow, key: string): string | number | null {
  if (key === 'name') {
    return row.name
  }
  const value = row[key as keyof LoadSummary]
  return typeof value === 'number' ? value : null
}

// 묶음별 표와 요청 이름별 표: 열이 같고, 정렬과 "모두 보기"도 같다. 정렬은 전체를 대상으로 한 뒤에 자른다.
function StatTable({
  rows,
  nameTitle,
  countTitle,
  caption,
  rpsTitle = '초당 요청 수',
  withCodes = false,
}: {
  rows: StatRow[]
  nameTitle: string
  countTitle: string
  caption: string
  rpsTitle?: string
  withCodes?: boolean
}) {
  const [sort, setSort] = useState<SortState>(null)
  const [showAll, setShowAll] = useState(false)
  const sorted = sort === null ? rows : sortRows(rows, (row) => cellValue(row, sort.key), sort.dir)
  const { shown, hidden } = limitNames(sorted, showAll)
  const columns: { key: string; label: string; sortable: boolean }[] = [
    { key: 'name', label: nameTitle, sortable: true },
    ...FIELD_COLUMNS.map(({ key, label }) => ({
      key,
      label: key === 'count' ? countTitle : key === 'rps' ? rpsTitle : label,
      sortable: true,
    })),
  ]
  if (withCodes) {
    columns.push({ key: 'codes', label: '실패 코드', sortable: false })
  }
  return (
    <>
      <div className="table-wrap">
        <table>
          <caption className="sr-only">{caption}</caption>
          <thead>
            <tr>
              {columns.map(({ key, label, sortable }) => (
                <th key={key} scope="col" aria-sort={sortable ? ariaSort(sort, key) : undefined} className={key === 'name' || key === 'codes' ? undefined : 'num'}>
                  {sortable ? (
                    <button type="button" className="sort-button" onClick={() => setSort(nextSort(sort, key))}>
                      {label}
                      {sort?.key === key ? (
                        <span aria-hidden="true"> {sort.dir === 'asc' ? '▲' : '▼'}</span>
                      ) : (
                        <span className="sort-hint" aria-hidden="true"> ↕</span>
                      )}
                    </button>
                  ) : (
                    label
                  )}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {shown.map((row) => (
              <tr key={row.name}>
                {columns.map(({ key }) => (
                  <td key={key} className={key === 'name' ? 'long' : key === 'codes' ? 'long' : 'num'}>
                    {key === 'name' && row.name}
                    {key === 'codes' && codesText(row.codes)}
                    {key !== 'name' && key !== 'codes' && formatLoadField(key as keyof LoadSummary, row[key as keyof LoadSummary] as number | null)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {hidden > 0 && (
        <button type="button" className="section-gap" onClick={() => setShowAll(true)}>
          모두 보기({rows.length}개)
        </button>
      )}
    </>
  )
}

// 부하 측정의 결과 화면: 묶음별 표(있을 때), 개별 요청 전체, 요청 이름별 표, 겹쳐 보기 그래프.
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
  const result = info.job_result ?? null
  const tool = info.job?.tool ?? result?.tool ?? ''
  const loadGaps = stats.data?.targets.find((item) => item.name === loadTarget?.name)?.gaps ?? []
  const groups = result?.groups ?? []
  const mixed = result !== null && isMixedOldResult(tool, Boolean(info.job?.simple), result)
  const oldFailures = result !== null && result.groups === undefined && result.names.some((item) => item.failed > 0)

  return (
    <>
    <section className="section">
      <h2>부하 결과</h2>
      {info.job?.simple && <p>시험 조건: {simpleText(info.job.simple)}</p>}
      {mixed && <div className="notice warn">{MIXED_NOTE}</div>}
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
          {groups.length > 0 && (
            <>
              <h3 className="section-gap">묶음별</h3>
              <StatTable rows={groups} nameTitle="묶음 이름" countTitle="실행 수" rpsTitle="초당 실행 수" caption="묶음별 결과" />
            </>
          )}

          <h3 className="section-gap">개별 요청 전체</h3>
          <div className="table-wrap">
            <table className="narrow">
              <caption className="sr-only">개별 요청 전체</caption>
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
          {oldFailures && <p className="note">이 측정은 실패 코드를 저장하지 않은 옛 결과입니다.</p>}
          <StatTable rows={result.names} nameTitle="요청 이름" countTitle="요청 수" caption="요청 이름별 결과" withCodes />
        </>
      )}
      <ErrorText message={stats.error} />
    </section>
    {/* 겹쳐 보기는 결과 구역과 나란한 별개의 구역이다 */}
    <LoadOverlay info={info} loadTarget={loadTarget} loadGaps={loadGaps} deviceTargets={deviceTargets} stats={stats} />
    </>
  )
}
