import { useEffect, useId, useRef, useState, type FormEvent } from 'react'
import { api, ApiError, type Device, type LlmJobBody, type LoadJobBody, type LlmModel, type RunCreate } from '../api'
import { ErrorText } from './common'
import { messageOf, isConnectionError } from '../errors'
import { buildJobBody, pruneForm, validateJobForm, type JobForm } from '../llm'
import { routeHref } from '../route'
import { needsPassword } from './useDeviceCheck'
import { LlmJobPart } from './LlmJobPart'
import { LoadJobPart } from './LoadJobPart'
import { applyPrefs, buildLoadBody, changeTool, clearValues, EMPTY_LOAD_FORM, emptyValueNote, loadPrefs, savePrefs, validateLoadForm, type LoadForm } from '../load'

// 저장소를 쓸 수 없으면(브라우저 설정 등) 저장하지 않는다.
function browserStore() {
  try {
    return window.localStorage
  } catch {
    return undefined
  }
}

const EMPTY_JOB: JobForm = {
  modelIds: [],
  prompts: [''],
  repeat: '1',
  maxTokens: '',
  temperature: '',
  timeoutSec: '300',
  allowExternal: false,
  apiKeys: {},
}

type HostKeyNoticeState = { deviceName: string; code: string; fingerprint?: string }

function hostKeyNotice(error: ApiError): HostKeyNoticeState | null {
  const detail = error.detail
  if (detail && typeof detail === 'object' && 'code' in detail && typeof detail.code === 'string') {
    const device = 'device' in detail && typeof detail.device === 'string' ? detail.device : ''
    const fingerprint = 'fingerprint' in detail && typeof detail.fingerprint === 'string' ? detail.fingerprint : undefined
    return { deviceName: device, code: detail.code, fingerprint }
  }
  return null
}

// 측정 시작에서 나온 서버 키 문제. 지문은 연결 확인 API로 수락하고, 측정 시작은 사용자가 다시 누른다.
function HostKeyNotice({ notice, devices }: { notice: HostKeyNoticeState; devices: Device[] }) {
  const device = devices.find((item) => item.name === notice.deviceName)
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const passwordId = useId()

  if (notice.code === 'changed_host_key') {
    return (
      <div className="warning" role="alert">
        <p>장비 '{notice.deviceName}': 저장된 서버 키와 다릅니다. 서버가 바뀌었거나 다른 곳으로 연결되고 있을 수 있습니다.</p>
        <p>서버 관리자와 확인하기 전에는 이 장비에 연결할 수 없습니다.</p>
        <p>서버를 다시 설치해서 바뀐 것이 확실하면, 데이터 폴더의 known_hosts 파일에서 이 서버의 줄을 지운 뒤 다시 확인하세요.</p>
      </div>
    )
  }
  if (done) {
    return <p role="status">지문을 저장했습니다. 측정 시작을 다시 누르세요.</p>
  }
  async function accept() {
    if (!device || !notice.fingerprint) {
      return
    }
    setBusy(true)
    setError(null)
    try {
      await api.checkDevice(device.id, {
        accept_host_key: notice.fingerprint,
        ...(needsPassword(device) ? { password } : {}),
      })
      setDone(true)
    } catch (caught) {
      if (!isConnectionError(caught)) {
        setError(messageOf(caught))
      }
    } finally {
      setPassword('')
      setBusy(false)
    }
  }
  return (
    <div className="warning">
      <p>장비 '{notice.deviceName}': 처음 접속하는 서버입니다.</p>
      <p>
        서버 지문: <code>{notice.fingerprint}</code>
      </p>
      <p>서버 관리자에게 받은 지문과 같은지 확인하세요. 같을 때만 아래 버튼을 누르세요.</p>
      <ErrorText message={error} />
      <form
        className="inline-form"
        onSubmit={(event: FormEvent) => {
          event.preventDefault()
          void accept()
        }}
      >
        {device && needsPassword(device) && (
          <>
            <label htmlFor={passwordId}>지문 확인 뒤 비밀번호를 다시 입력하세요</label>
            <input
              id={passwordId}
              type="password"
              autoComplete="new-password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
            />
          </>
        )}
        <button type="submit" disabled={busy || !device}>
          지문이 같습니다
        </button>
      </form>
    </div>
  )
}

// 작업 선택지와 한 줄 설명. 없음, LLM 응답 비교, k6, JMeter 네 개다.
const JOB_CHOICES: { kind: 'none' | 'llm' | 'k6' | 'jmeter'; label: string; note: string }[] = [
  { kind: 'none', label: '없음', note: '장비만 측정합니다.' },
  { kind: 'llm', label: 'LLM 응답 비교', note: '여러 모델에 같은 질문을 보내 답변과 응답 시간을 비교합니다.' },
  { kind: 'k6', label: '부하 테스트(k6)', note: '준비된 k6 시나리오를 실행하고 요청 수와 응답 시간을 봅니다.' },
  { kind: 'jmeter', label: '부하 테스트(JMeter)', note: '준비된 JMeter 시나리오를 실행하고 요청 수와 응답 시간을 봅니다.' },
]

export function RunStartForm({
  projectId,
  devices,
  models,
  open = true,
  active = true,
}: {
  projectId: number
  devices: Device[]
  models: LlmModel[]
  open?: boolean // 양식이 열려 있는지. 닫으면 비밀번호와 키를 지운다. 값은 남는다.
  active?: boolean // 이 탭이 보이는 중인지. 숨기면 비밀번호와 키를 지운다.
}) {
  const [name, setName] = useState('')
  const [jobKind, setJobKind] = useState<'none' | 'llm' | 'load'>('none')
  const [job, setJob] = useState<JobForm>(EMPTY_JOB)
  const store = browserStore()
  // 부하 입력은 저장된 경로와 변수 이름을 먼저 채운다. 변수 값은 저장하지 않으므로 비어 있다.
  const [load, setLoad] = useState<LoadForm>(() => applyPrefs(EMPTY_LOAD_FORM, loadPrefs(store)))
  useEffect(() => {
    savePrefs(store, load)
  }, [store, load])
  // 목록에서 사라진 모델은 고른 것에서 뺀다. 화면, 검사, 요청이 모두 이 값을 쓴다.
  const view = pruneForm(job, models)
  const [unchecked, setUnchecked] = useState<number[]>([])
  const [timed, setTimed] = useState(false)
  const [minutes, setMinutes] = useState('10')
  const [seconds, setSeconds] = useState('0')
  const [intervalText, setIntervalText] = useState('1')
  const [passwords, setPasswords] = useState<Record<number, string>>({})
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [hostKey, setHostKey] = useState<HostKeyNoticeState | null>(null)
  const [activeId, setActiveId] = useState<number | null>(null)
  const [busyNotice, setBusyNotice] = useState(false)
  const ids = { name: useId(), interval: useId(), minutes: useId(), seconds: useId() }
  const nameRef = useRef<HTMLInputElement>(null)
  // 양식이 열리면 측정 이름 칸에 초점을 둔다
  useEffect(() => {
    if (open) {
      nameRef.current?.focus()
    }
  }, [open])

  // 양식을 접거나 탭을 옮기면 비밀번호와 API 키를 지운다. 질문과 입력한 값은 남는다.
  // 보이는 상태가 바뀔 때 화면을 그리면서 맞춘다(효과로 상태를 바꾸지 않는다).
  const hiddenNow = !open || !active
  const [wasHidden, setWasHidden] = useState(hiddenNow)
  if (hiddenNow !== wasHidden) {
    setWasHidden(hiddenNow)
    if (hiddenNow) {
      setPasswords({})
      setJob((current) => (Object.keys(current.apiKeys).length === 0 ? current : { ...current, apiKeys: {} }))
    }
  }

  const selected = devices.filter((device) => !unchecked.includes(device.id))
  const askPasswords = selected.filter((device) => needsPassword(device))

  async function submit(event: FormEvent) {
    event.preventDefault()
    setError(null)
    setHostKey(null)
    setActiveId(null)
    const intervalSec = Number(intervalText)
    if (!name.trim()) {
      setError('측정 이름을 입력하세요.')
      return
    }
    const useLlm = jobKind === 'llm'
    const useLoad = jobKind === 'load'
    if (!useLlm && !useLoad && selected.length === 0) {
      setError('장비를 하나 이상 고르세요.')
      return
    }
    if (!Number.isInteger(intervalSec) || intervalSec < 1 || intervalSec > 60) {
      setError('측정 간격은 1초부터 60초까지 입력하세요.')
      return
    }
    let durationSec: number | undefined
    if (timed) {
      durationSec = Number(minutes) * 60 + Number(seconds)
      if (!Number.isInteger(durationSec) || durationSec < 1 || durationSec > 86400) {
        setError('측정 시간은 1초부터 24시간까지 입력하세요.')
        return
      }
      if (durationSec < intervalSec) {
        setError('측정 시간은 측정 간격보다 길어야 합니다.')
        return
      }
    }
    const passwordsToSend: Record<string, string> = {}
    for (const device of askPasswords) {
      const value = passwords[device.id] ?? ''
      if (value === '') {
        setError(`장비 '${device.name}'의 비밀번호를 입력하세요.`)
        return
      }
      passwordsToSend[String(device.id)] = value
    }
    let jobBody: LlmJobBody | LoadJobBody | undefined
    if (useLlm) {
      const jobError = validateJobForm(view, models)
      if (jobError !== null) {
        setError(jobError)
        return
      }
      jobBody = buildJobBody(view, models)
    }
    if (useLoad) {
      const loadError = validateLoadForm(load)
      if (loadError !== null) {
        setError(loadError)
        return
      }
      jobBody = buildLoadBody(load)
    }
    const body: RunCreate = { name: name.trim(), device_ids: selected.map((device) => device.id), interval_sec: intervalSec }
    if (durationSec !== undefined) {
      body.duration_sec = durationSec
    }
    if (Object.keys(passwordsToSend).length > 0) {
      body.passwords = passwordsToSend
    }
    if (jobBody !== undefined) {
      body.job = jobBody
    }
    setBusy(true)
    setBusyNotice(true)
    try {
      const run = await api.createRun(projectId, body)
      // 시작에 성공했을 때만 변수 값을 비운다. 실패하면 값은 그대로 남는다.
      setLoad((current) => clearValues(current))
      window.location.hash = routeHref({ name: 'run', id: run.id })
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 409) {
        const notice = hostKeyNotice(caught)
        if (notice) {
          setHostKey(notice)
        } else if (caught.message.includes('진행 중')) {
          setError(caught.message)
          const active = await api.activeRun().catch(() => null)
          setActiveId(active ? active.id : null)
        } else {
          setError(caught.message)
        }
      } else if (!isConnectionError(caught)) {
        setError(messageOf(caught))
      }
    } finally {
      setPasswords({})
      setJob((current) => ({ ...current, apiKeys: {} })) // 키는 비운다. 질문은 남는다.
      setBusy(false)
      setBusyNotice(false)
    }
  }

  return (
    <div hidden={!open}>
      {hostKey && <HostKeyNotice notice={hostKey} devices={devices} />}
      <form onSubmit={submit} className="start-form">
        <ErrorText message={error} />
        {activeId !== null && (
          <p>
            진행 중인 측정으로 가기: <a href={routeHref({ name: 'run', id: activeId })}>측정 보기</a>
          </p>
        )}

        <fieldset className="group">
          <legend>기본</legend>
          <div className="form-grid">
            <label htmlFor={ids.name}>측정 이름</label>
            <input
              id={ids.name}
              ref={nameRef}
              value={name}
              onChange={(event) => setName(event.target.value)}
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

            <label htmlFor={ids.interval}>측정 간격(초)</label>
            <input id={ids.interval} type="number" min={1} max={60} value={intervalText} onChange={(event) => setIntervalText(event.target.value)} />
          </div>
        </fieldset>

        <fieldset className="group">
          <legend>장비</legend>
          <fieldset className="device-picks">
            <legend className="sr-only">측정할 장비</legend>
            {devices.map((device) => (
              <label key={device.id} className="check">
                <input
                  type="checkbox"
                  checked={!unchecked.includes(device.id)}
                  onChange={(event) =>
                    setUnchecked((list) =>
                      event.target.checked ? list.filter((id) => id !== device.id) : [...list, device.id],
                    )
                  }
                />{' '}
                {device.name} ({device.kind === 'windows' ? 'Windows' : 'Linux'})
              </label>
            ))}
          </fieldset>
          {jobKind === 'llm' && (
            <p className="note">장비를 함께 고르면 모델이 도는 동안의 CPU와 메모리를 함께 볼 수 있습니다.</p>
          )}
          {jobKind === 'load' && selected.length === 0 && (
            <p className="note">장비를 함께 고르면 부하와 CPU·메모리를 겹쳐 볼 수 있습니다.</p>
          )}
          {jobKind === 'load' && selected.some((device) => device.kind === 'windows') && (
            <p className="note">이 PC에서 부하를 만들므로 내 PC의 값에는 부하 도구가 쓰는 자원이 들어갑니다.</p>
          )}
        </fieldset>

        <fieldset className="group">
          <legend>함께 할 작업</legend>
          <div className="choices">
            {JOB_CHOICES.map((choice) => {
              const checked =
                choice.kind === 'none'
                  ? jobKind === 'none'
                  : choice.kind === 'llm'
                    ? jobKind === 'llm'
                    : jobKind === 'load' && load.tool === choice.kind
              return (
                <label key={choice.kind} className="choice">
                  <input
                    type="radio"
                    name={`${ids.name}-job`}
                    checked={checked}
                    onChange={() => {
                      if (choice.kind === 'none' || choice.kind === 'llm') {
                        setJobKind(choice.kind)
                        return
                      }
                      setJobKind('load')
                      setLoad((current) => changeTool(current, choice.kind === 'jmeter' ? 'jmeter' : 'k6'))
                    }}
                  />
                  <span>
                    <span className="choice-label">{choice.label}</span>
                    <span className="note">{choice.note}</span>
                  </span>
                </label>
              )
            })}
          </div>

          {jobKind === 'llm' && <LlmJobPart models={models} value={view} onChange={setJob} />}
          {jobKind === 'load' && <LoadJobPart value={load} onChange={setLoad} />}
          {(jobKind === 'llm' || jobKind === 'load') && (
            <p className="note">작업이 끝나면 자동으로 끝납니다. 시간을 지정하면 그때 중단합니다.</p>
          )}
        </fieldset>

        {askPasswords.map((device) => (
          <PasswordField
            key={device.id}
            device={device}
            value={passwords[device.id] ?? ''}
            onChange={(value) => setPasswords((list) => ({ ...list, [device.id]: value }))}
          />
        ))}

        <div className="section-gap form-row">
          <button type="submit" className="primary" disabled={busy}>
            측정 시작
          </button>
          {jobKind === 'load' && emptyValueNote(load.variables) !== null && (
            <p role="status" className="note">
              {emptyValueNote(load.variables)}
            </p>
          )}
          {busyNotice && <span role="status"> 장비에 연결하는 중입니다. 최대 1분쯤 걸릴 수 있습니다.</span>}
        </div>
      </form>
    </div>
  )
}

function PasswordField({ device, value, onChange }: { device: Device; value: string; onChange: (value: string) => void }) {
  const id = useId()
  return (
    <div className="form-row">
      <label htmlFor={id}>{device.name} 비밀번호</label>
      <input id={id} type="password" autoComplete="new-password" value={value} onChange={(event) => onChange(event.target.value)} />
    </div>
  )
}
