import { useState } from 'react'
import type { LoadResult } from '../api'
import { formatLoadDiff, formatLoadField, formatPercentChange } from '../format'
import { alignOldGroups, limitNames, loadCompareRows, MIXED_NOTE, unionNames, type LoadCompareRow } from '../load'
import { deltaMark } from '../resultRules'
import { Alert, Tip } from './ui'

// 부하 결과 비교 구역: 요청 이름은 처음에 50개까지만 보이고, 나머지는 "모두 보기"로 연다. 비교 값은 이 화면에서 계산한다.
// 묶음 행은 요청 이름 행보다 앞에 오고 개수가 적어 모두 보인다. 옛 결과의 값은 alignOldGroups로 맞춘다.
export function LoadCompareSection({
  base,
  other,
  baseMixed = false,
  otherMixed = false,
}: {
  base: LoadResult | null
  other: LoadResult | null
  baseMixed?: boolean
  otherMixed?: boolean
}) {
  const [showAll, setShowAll] = useState(false)
  const aligned = alignOldGroups(base, other, baseMixed, otherMixed)
  const names = unionNames(aligned.base, aligned.other)
  const { shown, hidden } = limitNames(names, showAll)
  const rows = loadCompareRows(aligned.base, aligned.other, shown)
  return (
    <>
      {(baseMixed || otherMixed) && <Alert tone="warn" title={MIXED_NOTE} />}
      <LoadCompareTable rows={rows} />
      {hidden > 0 && (
        <button type="button" onClick={() => setShowAll(true)}>
          모두 보기({names.length}개)
        </button>
      )}
    </>
  )
}

// 부하 결과 비교 표: 기준, 비교, 차이(비교 − 기준), 차이(%). 한쪽에 없는 값은 "-"다.
export function LoadCompareTable({ rows }: { rows: LoadCompareRow[] }) {
  return (
    <div className="card">
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th scope="col">요청 이름</th>
            <th scope="col" className="nowrap">항목</th>
            <th scope="col" className="num">기준</th>
            <th scope="col" className="num">비교</th>
            <th scope="col" className="num">
              차이 <Tip label="차이">비교에서 기준을 뺀 값입니다.</Tip>
            </th>
            <th scope="col" className="num">증감률</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            <tr key={`${row.group}:${row.name}:${row.field}`}>
              <td className="long">{rows[index - 1]?.name === row.name && rows[index - 1]?.group === row.group ? (
                  <span className="sr-only">{row.name}</span>
                ) : row.group === 'group' ? (
                  `묶음: ${row.name}`
                ) : (
                  row.name
                )}
              </td>
              <td className="nowrap">{row.metric}</td>
              <td className="num">{formatLoadField(row.field, row.base)}</td>
              <td className="num">
                {formatLoadField(row.field, row.other)}
                {row.basisDiffers === true && <span className="cell-sub">계산 기준이 다름</span>}
              </td>
              <td className="num">{formatLoadDiff(row.field, row.diff)}</td>
              <td className="num">
                {deltaMark(row.percent)} {formatPercentChange(row.percent)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
    </div>
  )
}
