// 맵 아래의 측정 시작. 요약 한 줄과 단추, 누르면 짧은 양식이 열린다.
// 연결되지 않은 장비가 있어도 막지 않는다. 비밀번호 칸을 비우면 그 장비는 연결하지 않고 측정한다.

import { useId, useState, type FormEvent } from 'react'
import { api, ApiError, type Device } from '../api'
import { isConnectionError, messageOf } from '../errors'
import { routeHref } from '../route'
import { buildRunBody, defaultRunName, EMPTY_PASSWORD_NOTE, passwordDevices, type RunFormValues } from '../runRequest'
import { ErrorText } from './common'
import { PlanCard } from './PlanCard'
import type { StoredPlan } from '../api'

export function MapStart({
  projectId,
  chosen,
  summary,
  active,
  planVersion,
  onPlanConfirm,
}: {
  projectId: number
  chosen: Device[]
  summary: string
  active: boolean
  planVersion: number
  onPlanConfirm: (plan: StoredPlan) => void
}) {
  const [open, setOpen] = useState(false)
  const [name, setName] = useState('')
  const [nameEdited, setNameEdited] = useState(false)
  const [timed, setTimed] = useState(false)
  const [minutes, setMinutes] = useState('10')
  const [seconds, setSeconds] = useState('0')
  const [passwords, setPasswords] = useState<Record<number, string>>({})
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [activeId, setActiveId] = useState<number | null>(null)
  const ids = { name: useId(), minutes: useId(), seconds: useId() }
  const askPasswords = passwordDevices(chosen)

  // 양식을 접거나 탭을 옮기면 비밀번호를 지운다. 이름과 시간은 남는다.
  const hidden = !open || !active
  if (hidden && Object.keys(passwords).length > 0) {
    setPasswords({})
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    setError(null)
    setActiveId(null)
    const form: RunFormValues = { name, intervalText: '1', timed, minutes, seconds }
    const built = buildRunBody(form, chosen, passwords)
    if (!built.ok) {
      setError(built.error)
      setPasswords({})
      return
    }
    setBusy(true)
    try {
      const run = await api.createRun(projectId, built.body)
      window.location.hash = routeHref({ name: 'run', id: run.id })
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 409 && caught.message.includes('진행 중')) {
        setError(caught.message)
        const active2 = await api.activeRun().catch(() => null)
        setActiveId(active2 ? active2.id : null)
      } else if (!isConnectionError(caught)) {
        setError(messageOf(caught))
      }
    } finally {
      setPasswords({})
      setBusy(false)
    }
  }

  return (
    <section className="map-start" aria-label="측정 시작">
      {active && <PlanCard projectId={projectId} version={planVersion} onConfirm={onPlanConfirm} />}
      <div className="form-row">
        <p role="status">{summary}</p>
        <button
          type="button"
          className={open ? undefined : 'primary'}
          aria-expanded={open}
          onClick={() => {
            // 양식을 열 때의 시각으로 이름을 채운다. 사용자가 고친 이름은 그대로 둔다.
            if (!open && !nameEdited) {
              setName(defaultRunName(new Date()))
            }
            setOpen(!open)
          }}
        >
          {open ? '양식 닫기' : '측정 시작'}
        </button>
      </div>
      <p className="note">
        LLM 응답 비교와 부하 테스트는 <a href={routeHref({ name: 'project', id: projectId, tab: 'runs' })}>측정 탭</a>에서
        시작하세요.
      </p>
      {open && (
        <form onSubmit={submit} className="start-form">
          <ErrorText message={error} />
          {activeId !== null && (
            <p>
              진행 중인 측정으로 가기: <a href={routeHref({ name: 'run', id: activeId })}>측정 보기</a>
            </p>
          )}
          <div className="form-grid">
            <label htmlFor={ids.name}>측정 이름</label>
            <input
              id={ids.name}
              value={name}
              onChange={(event) => {
                setNameEdited(true)
                setName(event.target.value)
              }}
              required
            />
            <span>측정 시간</span>
            <fieldset className="duration">
              <legend className="sr-only">측정 시간 방식</legend>
              <label className="check">
                <input type="radio" name={`${ids.name}-mode`} checked={!timed} onChange={() => setTimed(false)} /> 직접 종료
              </label>
              <label className="check">
                <input type="radio" name={`${ids.name}-mode`} checked={timed} onChange={() => setTimed(true)} /> 시간 지정
              </label>
              {timed && (
                <span className="inline-form">
                  <label htmlFor={ids.minutes}>분</label>
                  <input id={ids.minutes} type="number" min={0} value={minutes} onChange={(event) => setMinutes(event.target.value)} />
                  <label htmlFor={ids.seconds}>초</label>
                  <input id={ids.seconds} type="number" min={0} max={59} value={seconds} onChange={(event) => setSeconds(event.target.value)} />
                </span>
              )}
            </fieldset>
          </div>
          <p className="note">측정 간격은 1초입니다.</p>
          {askPasswords.map((device) => (
            <PasswordRow
              key={device.id}
              device={device}
              value={passwords[device.id] ?? ''}
              onChange={(value) => setPasswords((list) => ({ ...list, [device.id]: value }))}
            />
          ))}
          {askPasswords.length > 0 && (
            <p className="note">비밀번호는 저장하지 않습니다. 이 측정을 시작할 때만 쓰고 바로 지웁니다.</p>
          )}
          <div className="form-row">
            <button type="submit" className="primary" disabled={busy}>
              시작
            </button>
            {busy && <span role="status">장비에 연결하는 중입니다. 최대 1분쯤 걸릴 수 있습니다.</span>}
          </div>
        </form>
      )}
    </section>
  )
}

function PasswordRow({ device, value, onChange }: { device: Device; value: string; onChange: (value: string) => void }) {
  const id = useId()
  return (
    <div className="form-row">
      <label htmlFor={id}>{device.name} 비밀번호</label>
      <input id={id} type="password" autoComplete="new-password" value={value} onChange={(event) => onChange(event.target.value)} />
      {value === '' && <span className="note">{EMPTY_PASSWORD_NOTE}</span>}
    </div>
  )
}
