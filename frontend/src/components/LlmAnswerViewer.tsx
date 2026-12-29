import { useId, useState } from 'react'
import type { LlmAnswer } from '../api'
import { formatMetricValue, formatSeconds } from '../format'
import { answerNote, answerStatusText, groupAnswers, missingAnswerText, type TargetState } from '../llm'
import { Badge, Icon } from './ui'
import { stepIndex } from '../resultRules'

// 답변 보기: 질문을 하나씩 고르고(이전, 다음), 반복을 고른다. 모델의 답변을 나란히 둔다.
// 답변은 받은 글 그대로 글자로 보여 준다(HTML로 해석하지 않는다). 긴 답변은 정해진 높이에서 스크롤한다.
export function LlmAnswerViewer({
  answers,
  models,
  prompts,
  repeat,
  running,
  targets,
}: {
  answers: LlmAnswer[]
  models: string[]
  prompts: string[]
  repeat: number
  running: boolean
  targets: Record<string, TargetState>
}) {
  const [promptIndex, setPromptIndex] = useState(1)
  const [repeatIndex, setRepeatIndex] = useState(1)
  const repeatId = useId()
  const total = prompts.length
  const group = groupAnswers(answers).find((item) => item.promptIndex === promptIndex && item.repeatIndex === repeatIndex)
  const prompt = prompts[promptIndex - 1] ?? ''

  if (total === 0) {
    return <p>질문이 없습니다.</p>
  }

  return (
    <section className="stack">
      <div className="row">
        <button type="button" className="icon-only" aria-label="이전 질문" onClick={() => setPromptIndex((value) => stepIndex(value, total, -1))} disabled={promptIndex <= 1}>
          <Icon name="arrow-left" />
        </button>
        <span>
          질문 {promptIndex} / {total}
        </span>
        <button type="button" className="icon-only" aria-label="다음 질문" onClick={() => setPromptIndex((value) => stepIndex(value, total, 1))} disabled={promptIndex >= total}>
          <Icon name="arrow-right" />
        </button>
        {repeat > 1 && (
          <>
            <label htmlFor={repeatId}>반복</label>
            <select id={repeatId} value={repeatIndex} onChange={(event) => setRepeatIndex(Number(event.target.value))}>
              {Array.from({ length: repeat }, (_item, index) => (
                <option key={index} value={index + 1}>
                  {index + 1}회
                </option>
              ))}
            </select>
          </>
        )}
      </div>
      <pre className="prompt-text" tabIndex={0} aria-label={`질문 ${promptIndex}`}>
        {prompt}
      </pre>
      <div className="answer-grid">
        {models.map((name) => {
          const answer = group?.answers.find((item) => item.target === name)
          return <AnswerCard key={name} name={name} answer={answer} missing={missingAnswerText(running, targets[name])} />
        })}
      </div>
    </section>
  )
}

function AnswerCard({ name, answer, missing }: { name: string; answer: LlmAnswer | undefined; missing: string }) {
  if (!answer) {
    return (
      <article className="answer-card">
        <h3>{name}</h3>
        <p className="muted">{missing}</p>
      </article>
    )
  }
  const note = answerNote(answer)
  const metrics = answer.metrics ?? {}
  return (
    <article className="answer-card">
      <h3>
        {name} <Badge tone={answer.status === 'completed' ? 'ok' : answer.status === 'failed' ? 'bad' : undefined}>{answerStatusText(answer)}</Badge>
      </h3>
      {answer.status === 'completed' && (
        <ul className="answer-metrics">
          <li>첫 글자까지 {formatSeconds(metrics.llm_first_token_sec)}</li>
          <li>전체 시간 {formatSeconds(metrics.llm_total_sec)}</li>
          <li>생성 속도 {metrics.llm_tokens_per_sec === undefined ? '-' : formatMetricValue('llm_tokens_per_sec', metrics.llm_tokens_per_sec)}</li>
          <li>출력 토큰 {metrics.llm_output_tokens === undefined ? '-' : formatMetricValue('llm_output_tokens', metrics.llm_output_tokens)}</li>
        </ul>
      )}
      {note !== null && <p className="muted">{note}</p>}
      <div className="answer-scroll" role="region" aria-label={`${name}의 답변`} tabIndex={0}>
        <pre className="answer-text">{answer.text ?? ''}</pre>
      </div>
    </article>
  )
}
