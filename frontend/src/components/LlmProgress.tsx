import type { LlmAnswer } from '../api'
import { progressOf, type TargetState } from '../llm'
import { LlmAnswerViewer } from './LlmAnswerViewer'
import { Skeleton } from './ui'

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
    return <Skeleton lines={3} />
  }
  const progress = progressOf(answers, models)
  return (
    <section className="stack">
      <p role="status">
        끝난 요청 {progress.finished} / {total}
      </p>
      <progress max={total} value={progress.finished} aria-label="LLM 요청 진행률" />
      <dl className="meta">
        {models.map((name) => (
          <div key={name}>
            <dt>{name}</dt>
            <dd>
              완료 {progress.byModel[name]?.completed ?? 0} · 실패 {progress.byModel[name]?.failed ?? 0}
            </dd>
          </div>
        ))}
      </dl>
      <LlmAnswerViewer answers={answers} models={models} prompts={prompts} repeat={repeat} running targets={targets} />
    </section>
  )
}
