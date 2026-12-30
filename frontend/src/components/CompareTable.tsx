import type { CompareRow } from '../series'
import { deltaMark } from '../resultRules'
import { formatDiff, formatMetricValue, formatPercentChange, metricLabel, shortUntilText, targetLabel } from '../format'
import { Tip } from './ui'

// 비교 표. 값은 서버 통계를 그대로 쓰고 차이와 증감률만 계산한다. 색으로 좋고 나쁨을 나누지 않는다.
// 한쪽에 없는 장비나 지표는 그쪽을 "-"로 쓴다.
export function CompareTable({ rows, mixedMemory }: { rows: CompareRow[]; mixedMemory: boolean }) {
  return (
    <div className="card">
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th scope="col">장비</th>
            <th scope="col">
              지표 {mixedMemory && <Tip label="메모리 기준">메모리를 세는 기준이 장비마다 달라 그대로 견주기 어렵습니다.</Tip>}
            </th>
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
            <tr key={`${row.kind}:${row.name}:${row.metric}:${row.stat}`}>
              <td>{rows[index - 1]?.name === row.name && rows[index - 1]?.kind === row.kind ? <span className="sr-only">{targetLabel(row)}</span> : targetLabel(row)}</td>
              <td>{metricLabel(row.metric)}</td>
              <td className="num">
                {formatMetricValue(row.metric, row.base)}
                {row.baseShortUntilSec != null && <span className="cell-sub">{shortUntilText(row.baseShortUntilSec)}</span>}
              </td>
              <td className="num">
                {formatMetricValue(row.metric, row.other)}
                {row.otherShortUntilSec != null && <span className="cell-sub">{shortUntilText(row.otherShortUntilSec)}</span>}
              </td>
              <td className="num">{formatDiff(row.metric, row.diff)}</td>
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
