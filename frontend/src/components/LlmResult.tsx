import type { LlmAnswer, RunStats } from '../api'
import { formatMetricValue, formatSeconds } from '../format'
import { bestCells, comparisonRows, type ComparisonRow, type TargetState } from '../llm'
import type { FetchState } from '../hooks'
import { ErrorText } from './common'
import { Skeleton, Tip } from './ui'
import { LlmAnswerViewer } from './LlmAnswerViewer'

type CellKey = Exclude<keyof ComparisonRow, 'name' | 'completed' | 'total'>

const COLUMNS: { key: CellKey; title: string; format: (value: number | null) => string }[] = [
  { key: 'firstAvg', title: '첫 글자까지 평균', format: (v) => formatSeconds(v) },
  { key: 'firstP95', title: '첫 글자까지 95백분위', format: (v) => formatSeconds(v) },
  { key: 'totalAvg', title: '전체 응답 평균', format: (v) => formatSeconds(v) },
  { key: 'totalP95', title: '전체 응답 95백분위', format: (v) => formatSeconds(v) },
  { key: 'tokensAvg', title: '생성 속도 평균', format: (v) => (v === null ? '-' : formatMetricValue('llm_tokens_per_sec', v)) },
  { key: 'outputAvg', title: '출력 토큰 평균', format: (v) => (v === null ? '-' : formatMetricValue('llm_output_tokens', v)) },
  { key: 'loadMax', title: '모델 불러오기 최대', format: (v) => formatSeconds(v) },
]

// LLM 결과: 모델 비교 표와 답변 보기. 값은 서버의 stats를 그대로 쓰고 여기서는 고르기만 한다.
export function LlmResult({
  answers,
  stats,
  models,
  prompts,
  repeat,
  ollama,
  targets,
}: {
  answers: FetchState<LlmAnswer[]>
  stats: FetchState<RunStats>
  models: string[]
  prompts: string[]
  repeat: number
  ollama: boolean
  targets: Record<string, TargetState>
}) {
  if (answers.loading || stats.loading) {
    return <Skeleton lines={4} />
  }
  if (answers.data === null) {
    return (
      <section className="card card-pad">
        <h2>LLM 응답 비교</h2>
        <ErrorText message={answers.error} />
        <button type="button" onClick={answers.retry}>
          다시 읽기
        </button>
      </section>
    )
  }
  const rows = stats.data ? comparisonRows(models, stats.data.targets, answers.data, prompts.length * repeat) : null
  const best = rows ? bestCells(rows) : null
  return (
    <section className="stack">
      {stats.data === null && (
        <>
          <ErrorText message={stats.error} />
          <button type="button" onClick={stats.retry}>
            통계 다시 읽기
          </button>
        </>
      )}
      {rows && best && (
        <>
          <div className="card">
          <div className="table-wrap">
            <table className="llm-table">
              <thead>
                <tr>
                  <th scope="col">모델</th>
                  <th scope="col">완료 / 전체</th>
                  {COLUMNS.map((column) => (
                    <th key={column.key} scope="col" className="num">
                      {column.title}
                      {column.key === 'loadMax' && ollama && (
                        <>
                          {' '}
                          <Tip label="모델 불러오기">첫 요청에는 모델을 불러오는 시간이 들어갈 수 있습니다.</Tip>
                        </>
                      )}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((row, index) => (
                  <tr key={row.name}>
                    <td>{row.name}</td>
                    <td>
                      {row.completed} / {row.total}
                    </td>
                    {COLUMNS.map((column) => {
                      const value = row[column.key]
                      const isBest = best[column.key][index] && models.length > 1
                      return (
                        <td key={column.key} className={`num${isBest ? ' best' : ''}`}>
                          {isBest ? (
                            <>
                              <strong>{column.format(value)}</strong> <span className="best-mark">최고</span>
                            </>
                          ) : (
                            column.format(value)
                          )}
                        </td>
                      )
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          </div>
        </>
      )}
      <LlmAnswerViewer answers={answers.data} models={models} prompts={prompts} repeat={repeat} running={false} targets={targets} />
    </section>
  )
}
