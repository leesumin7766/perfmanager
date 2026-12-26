import type { CompareRow } from '../series'
import { formatDiff, formatMetricValue, formatPercentChange, metricLabel, targetLabel } from '../format'

const STAT_LABEL: Record<string, string> = { avg: '평균', max: '최대', p95: '95백분위' }

// 비교 표. 값은 서버 통계를 그대로 쓰고 차이와 증감률만 계산한다. 색으로 좋고 나쁨을 나누지 않는다.
// 한쪽에 없는 장비나 지표는 그쪽을 "-"로 쓴다.
export function CompareTable({ rows }: { rows: CompareRow[] }) {
  return (
    <div className="table-wrap section-gap">
      <table>
        <thead>
          <tr>
            <th scope="col">장비</th>
            <th scope="col">지표</th>
            <th scope="col">통계</th>
            <th scope="col" className="num">기준</th>
            <th scope="col" className="num">비교</th>
            <th scope="col" className="num">차이 (비교 − 기준)</th>
            <th scope="col" className="num">증감률</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={`${row.kind}:${row.name}:${row.metric}:${row.stat}`}>
              <td>{targetLabel(row)}</td>
              <td>{metricLabel(row.metric)}</td>
              <td>{STAT_LABEL[row.stat]}</td>
              <td className="num">{formatMetricValue(row.metric, row.base)}</td>
              <td className="num">{formatMetricValue(row.metric, row.other)}</td>
              <td className="num">{formatDiff(row.metric, row.diff)}</td>
              <td className="num">{formatPercentChange(row.percent)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
