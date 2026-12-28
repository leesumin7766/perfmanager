// 맵 아래의 준비된 측정 카드. AI나 사용자가 저장해 둔 측정을 보여 주고, 시작하거나 양식에서 고치게 한다.
// 장비가 연결되지 않아도 막지 않는다. 시작에 성공하면 이 카드의 준비된 측정을 지운다(그 뒤 새로 저장된 것은 남긴다).

import { useEffect, useState } from 'react'
import { api, type StoredPlan } from '../api'
import { deletePlanIfSame, durationLabel, needLines, nothingToRun, startBody, startKind } from '../ai/plan'
import { isConnectionError, messageOf } from '../errors'
import { routeHref } from '../route'
import { ErrorText } from './common'

function jobText(plan: StoredPlan): string {
  if (plan.job === null) {
    return '장비만 측정'
  }
  if (plan.job.type === 'llm') {
    return `LLM 응답 비교 (모델 ${plan.job.models.map((model) => model.name).join(', ')})`
  }
  return `부하 테스트(${plan.job.tool === 'k6' ? 'k6' : 'JMeter'})`
}

export function PlanCard({
  projectId,
  version,
  onConfirm,
}: {
  projectId: number
  version: number
  onConfirm: (plan: StoredPlan) => void
}) {
  const [plan, setPlan] = useState<StoredPlan | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  // 바뀐 것이 있을 때만 다시 그린다. 창에 초점이 돌아오거나 10초마다 다시 읽는다.
  useEffect(() => {
    let cancelled = false
    let last = ''
    function read() {
      if (document.visibilityState !== 'visible') {
        return
      }
      api.getPlan(projectId).then(
        (next) => {
          const key = JSON.stringify(next)
          if (!cancelled && key !== last) {
            last = key
            setPlan(next)
          }
        },
        (caught: unknown) => {
          if (!cancelled && !isConnectionError(caught)) {
            setError(messageOf(caught))
          }
        },
      )
    }
    read()
    const timer = window.setInterval(read, 10000)
    window.addEventListener('focus', read)
    return () => {
      cancelled = true
      window.clearInterval(timer)
      window.removeEventListener('focus', read)
    }
  }, [projectId, version])

  if (plan === null) {
    return null
  }
  const body = startBody(plan)
  const needs = needLines(plan)
  const empty = nothingToRun(plan)

  async function start() {
    if (body === null || plan === null) {
      return
    }
    setBusy(true)
    setError(null)
    try {
      const run = await api.createRun(projectId, body)
      await deletePlanIfSame(api, projectId, plan.created_at) // 시작은 됐으므로 이 준비된 측정을 지운다
      window.location.hash = routeHref({ name: 'run', id: run.id })
    } catch (caught) {
      if (!isConnectionError(caught)) {
        setError(messageOf(caught))
      }
    } finally {
      setBusy(false)
    }
  }

  async function discard() {
    setError(null)
    try {
      await api.deletePlan(projectId)
      setPlan(null)
    } catch (caught) {
      if (!isConnectionError(caught)) {
        setError(messageOf(caught))
      }
    }
  }

  return (
    <section className="plan-card section-gap" aria-label="준비된 측정">
      <h3>준비된 측정: {plan.name}</h3>
      <ul className="plan-facts">
        <li>장비: {plan.devices.length > 0 ? plan.devices.map((device) => device.name).join(', ') : '없음'}</li>
        <li>시간: {durationLabel(plan.duration_sec)}</li>
        <li>간격: {plan.interval_sec}초</li>
        <li>작업: {jobText(plan)}</li>
      </ul>
      {plan.removed.length > 0 && (
        <p className="note" role="status">
          지워진 항목은 뺐습니다: {plan.removed.join(', ')}
        </p>
      )}
      {empty !== null ? (
        <p className="note" role="status">
          {empty}
        </p>
      ) : needs.length > 0 ? (
        <p className="note">시작하려면 필요한 것: {needs.join(' / ')}</p>
      ) : (
        <p className="note">필요한 것이 없습니다.</p>
      )}
      <ErrorText message={error} />
      <div className="form-row">
        {empty === null && startKind(plan) === 'start' && (
          <>
            <button type="button" className="primary" disabled={busy} onClick={start}>
              이대로 시작
            </button>
            <button type="button" disabled={busy} onClick={() => onConfirm(plan)}>
              양식에서 고치기
            </button>
          </>
        )}
        {empty === null && startKind(plan) === 'confirm' && (
          <button type="button" className="primary" disabled={busy} onClick={() => onConfirm(plan)}>
            확인하고 시작
          </button>
        )}
        <button type="button" disabled={busy} onClick={discard}>
          지우기
        </button>
        {busy && <span role="status">시작하는 중입니다.</span>}
      </div>
    </section>
  )
}
