import { useState } from 'react'
import { type LoadSummary, type RunInfo, type RunStats } from '../api'
import { ErrorText } from './common'
import { formatLoadField } from '../format'
import {
  ariaSort,
  codesText,
  isMixedOldResult,
  limitNames,
  MIXED_NOTE,
  nextSort,
  sortRows,
  type SortState,
} from '../load'
import type { FetchState } from '../hooks'
import { failureIsBad } from '../resultRules'
import { Alert, Badge, Empty, Tip } from './ui'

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
  total,
}: {
  rows: StatRow[]
  nameTitle: string
  countTitle: string
  caption: string
  rpsTitle?: string
  total?: StatRow // 맨 윗줄 "전체". 정렬해도 맨 위에 있다
}) {
  const [sort, setSort] = useState<SortState>(null)
  const [showAll, setShowAll] = useState(false)
  const sorted = sort === null ? rows : sortRows(rows, (row) => cellValue(row, sort.key), sort.dir)
  const { shown, hidden } = limitNames(sorted, showAll)
  const columns: { key: string; label: string }[] = [
    { key: 'name', label: nameTitle },
    ...FIELD_COLUMNS.map(({ key, label }) => ({
      key,
      label: key === 'count' ? countTitle : key === 'rps' ? rpsTitle : label,
    })),
  ]
  return (
    <>
      <div className="card">
      <div className="table-wrap">
        <table>
          <caption className="sr-only">{caption}</caption>
          <thead>
            <tr>
              {columns.map(({ key, label }) => (
                <th key={key} scope="col" aria-sort={ariaSort(sort, key)} className={key === 'name' ? undefined : 'num'}>
                  <button type="button" className="sort-button" aria-label={`${caption} ${label} 정렬`} onClick={() => setSort(nextSort(sort, key))}>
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
            {[...(total === undefined ? [] : [total]), ...shown].map((row, index) => (
              <tr key={row === total ? 'total' : `${index}:${row.name}`} className={row === total ? 'total' : undefined}>
                {columns.map(({ key }) =>
                  key === 'name' ? (
                    <td key={key} className="long">
                      {row === total ? <strong>전체</strong> : row.name}
                      {(row.codes ?? []).length > 0 && <span className="cell-sub">실패 코드 {codesText(row.codes)}</span>}
                    </td>
                  ) : (
                    <td key={key} className={key === 'failure_percent' && failureIsBad(row.failure_percent) ? 'num bad-text' : 'num'}>
                      {formatLoadField(key as keyof LoadSummary, row[key as keyof LoadSummary] as number | null)}
                    </td>
                  ),
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      </div>
      {hidden > 0 && (
        <button type="button" onClick={() => setShowAll(true)}>
          모두 보기({rows.length}개)
        </button>
      )}
    </>
  )
}

// 부하 측정의 결과 화면: 묶음별 표(있을 때)와 요청 이름별 표(맨 윗줄은 개별 요청 전체).
// 값은 job_result의 것이다. 여기서는 정렬과 표시만 한다.
export function LoadResult({ info, stats }: { info: RunInfo; stats: FetchState<RunStats> }) {
  const result = info.job_result ?? null
  const tool = info.job?.tool ?? result?.tool ?? ''
  const groups = result?.groups ?? []
  const mixed = result !== null && isMixedOldResult(tool, Boolean(info.job?.simple), result)
  const oldFailures = result !== null && result.groups === undefined && result.names.some((item) => item.failed > 0)

  return (
    <section className="stack">
      {mixed && <Alert tone="warn" title={MIXED_NOTE} />}
      {result?.late_samples ? (
        <Alert tone="warn" title={`저장한 뒤에 늦게 온 결과 ${result.late_samples}개`}>
          <span>초별 값에는 들어가지 않았고, 전체 결과에는 포함했습니다.</span>
        </Alert>
      ) : null}
      {result !== null && result.unpaired_requests > 0 && (
        <Alert tone="warn" title={`짝이 맞지 않아 세지 못한 요청 ${result.unpaired_requests}개`} />
      )}
      {result?.threshold_failed && (
        <div>
          <Badge tone="warn">k6 기준 미달</Badge> <Tip label="k6 기준 미달">시나리오에 적은 기준(thresholds)을 넘지 못했습니다. 측정 실패는 아닙니다.</Tip>
        </div>
      )}
      {result === null ? (
        <Empty icon="info" title="요청 결과가 없습니다" />
      ) : (
        <>
          {groups.length > 0 && (
            <>
              <h2>
                묶음별 <Tip label="묶음별">묶음마다 인원과 흐름이 달라 묶음 전체의 평균은 내지 않습니다.</Tip>
              </h2>
              <StatTable rows={groups} nameTitle="묶음 이름" countTitle="실행 수" rpsTitle="초당 실행 수" caption="묶음별 결과" />
            </>
          )}

          {(groups.length > 0 || oldFailures) && (
            <h2>
              요청 이름별
              {oldFailures && (
                <>
                  {' '}
                  <Tip label="요청 이름별">실패 코드를 저장하지 않던 때의 결과입니다.</Tip>
                </>
              )}
            </h2>
          )}
          <StatTable rows={result.names} nameTitle="요청 이름" countTitle="요청 수" caption="요청 이름별 결과" total={{ ...result.overall, name: '전체' }} />
        </>
      )}
      <ErrorText message={stats.error} />
    </section>
  )
}
