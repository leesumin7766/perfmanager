import type { LlmAnswer } from '../api'
import { progressOf, type TargetState } from '../llm'
import { LlmAnswerViewer } from './LlmAnswerViewer'

// 진행 중인 LLM 측정: 끝난 요청 수와 모델별 완료, 실패. 끝난 답변은 바로 볼 수 있다.
export function LlmProgress({
  answers,
  models,
  prompts,
  repeat,
  total,
  targets,
}: {
  answers: LlmAnswer[] | null
  models: string[]
  prompts: string[]
  repeat: number
  total: number
  targets: Record<string, TargetState>
}) {
  if (answers === null) {
    return <p>답변 목록을 불러오는 중입니다.</p>
  }
  const progress = progressOf(answers, models)
  return (
    <section className="section">
      <h2>LLM 응답</h2>
      <p role="status">
        끝난 요청 {progress.finished} / 전체 {total}
      </p>
      <ul>
        {models.map((name) => (
          <li key={name}>
            {name}: 완료 {progress.byModel[name]?.completed ?? 0}, 실패 {progress.byModel[name]?.failed ?? 0}
          </li>
        ))}
      </ul>
      <LlmAnswerViewer answers={answers} models={models} prompts={prompts} repeat={repeat} running targets={targets} />
    </section>
  )
}
