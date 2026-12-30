// 결과 화면 맨 위의 진단 카드. 측정이 끝난 뒤에만 부른다(RunPage가 끝난 뒤에만 그린다).
// 계산은 서버가 한다. 여기서는 결론 줄과 항목을 보인다.
import { useState } from 'react'
import { api, type Finding } from '../api'
import { badgeLabel, badgeTone, conclusionOf, conclusionTone, openByDefault, splitCode } from '../diagnosis'
import { useFetch } from '../hooks'
import { ErrorRetry } from './common'
import { Badge, Skeleton, StateDot } from './ui'

export function DiagnosisCard({ runId }: { runId: number }) {
  const state = useFetch(`diagnosis:${runId}`, (signal) => api.getDiagnosis(runId, signal))
  const [toggled, setToggled] = useState<Record<number, boolean>>({})

  if (state.data === null) {
    if (state.loading) {
      return <Skeleton lines={1} />
    }
    return <ErrorRetry message={state.error} onRetry={state.retry} />
  }

  const diagnosis = state.data
  const conclusion = conclusionOf(diagnosis)

  return (
    <section className="card card-pad diagnosis" aria-labelledby="diagnosis-title">
      <div className="diagnosis-head">
        <h2 id="diagnosis-title">진단</h2>
        <StateDot tone={conclusionTone(diagnosis)}>{conclusion}</StateDot>
      </div>
      {diagnosis.level !== 'ok' && (
        <ol className="diagnosis-list">
          {diagnosis.findings.map((finding, index) => (
            <FindingItem
              key={`${finding.code}:${finding.target}:${finding.metric ?? ''}`}
              finding={finding}
              open={toggled[index] ?? openByDefault(index)}
              onToggle={() => setToggled({ ...toggled, [index]: !(toggled[index] ?? openByDefault(index)) })}
            />
          ))}
        </ol>
      )}
    </section>
  )
}

function FindingItem({ finding, open, onToggle }: { finding: Finding; open: boolean; onToggle: () => void }) {
  return (
    <li className="diagnosis-item">
      <Badge tone={badgeTone(finding)}>{badgeLabel(finding)}</Badge>
      <div className="diagnosis-body">
        <strong>{finding.title}</strong>
        <span className="muted">{finding.evidence}</span>
        <button
          type="button"
          className="ghost diagnosis-toggle"
          aria-expanded={open}
          aria-label={`${finding.title} ${open ? '조치 접기' : '조치 보기'}`}
          onClick={onToggle}
        >
          {open ? '조치 접기' : '조치 보기'}
        </button>
        {open && (
          <ol className="diagnosis-actions">
            {finding.actions.map((action) => (
              <li key={action}>
                {splitCode(action).map((piece, index) =>
                  piece.code ? <code key={index}>{piece.text}</code> : <span key={index}>{piece.text}</span>,
                )}
              </li>
            ))}
          </ol>
        )}
      </div>
    </li>
  )
}
