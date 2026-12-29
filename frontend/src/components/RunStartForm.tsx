import { useEffect, useId, useRef, useState, type FormEvent } from 'react'
import { api, ApiError, type Device, type LlmJobBody, type LoadJobBody, type LlmModel, type LoadTools, type RunCreate } from '../api'
import { ErrorText } from './common'
import { messageOf, isConnectionError } from '../errors'
import { buildJobBody, pruneForm, validateJobForm, type JobForm } from '../llm'
import { routeHref } from '../route'
import { buildRunBody, EMPTY_PASSWORD_NOTE, passwordDevices, type RunFormValues } from '../runRequest'
import { notStartedOf, type NotStarted, type NotStartedDevice } from '../startCheck'
import { LlmJobPart } from './LlmJobPart'
import { LoadJobPart } from './LoadJobPart'
import { needsPassword } from './useDeviceCheck'
import { deviceReasonText, sameNoticeContext, type NoticeContext } from '../checkRules'
import { applyPrefs, buildLoadBody, changeTool, clearValues, currentPaths, EMPTY_LOAD_FORM, emptyValueNote, isSimple, loadPrefs, savePrefs, TOOL_DOWNLOAD_ID, toolProblem, trimPath, validateLoadForm, type LoadForm } from '../load'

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

// 작업 선택지와 한 줄 설명. 없음, LLM 응답 비교, k6, JMeter 네 개다.
const JOB_CHOICES: { kind: 'none' | 'llm' | 'k6' | 'jmeter'; label: string; note: string }[] = [
  { kind: 'none', label: '없음', note: '장비만 측정합니다.' },
  { kind: 'llm', label: 'LLM 응답 비교', note: '여러 모델에 같은 질문을 보내 답변과 응답 시간을 비교합니다.' },
  { kind: 'k6', label: '부하 테스트(k6)', note: '준비된 k6 시나리오를 실행하고 요청 수와 응답 시간을 봅니다.' },
  { kind: 'jmeter', label: '부하 테스트(JMeter)', note: '주소와 동시 접속자 수만 넣거나 준비된 시나리오를 실행하고, 요청 수와 응답 시간을 봅니다.' },
]

// 시작하지 못한 이유와, 그때의 장비, 작업, 시나리오, 비밀번호 칸 값. 칸이 바뀌면 이 안내를 지운다.
type NoticeState = NotStarted & NoticeContext

export function RunStartForm({
  projectId,
  devices,
  models,
  chosenIds,
  onChosenChange,
  open = true,
  active = true,
}: {
  projectId: number
  devices: Device[]
  models: LlmModel[]
  chosenIds: number[] // 고른 장비. 맵과 함께 쓰므로 부모가 가지고 있다.
  onChosenChange: (ids: number[]) => void
  open?: boolean // 양식이 열려 있는지. 닫으면 비밀번호와 키를 지운다. 값은 남는다.
  active?: boolean // 이 탭이 보이는 중인지. 숨기면 비밀번호와 키를 지운다.
}) {
  const store = browserStore()
  const [name, setName] = useState('')
  const [jobKind, setJobKind] = useState<'none' | 'llm' | 'load'>('none')
  const [job, setJob] = useState<JobForm>(EMPTY_JOB)
  // 부하 입력은 저장된 경로와 변수 이름을 먼저 채운다. 변수 값은 저장하지 않으므로 비어 있다.
  const [load, setLoad] = useState<LoadForm>(() => applyPrefs(EMPTY_LOAD_FORM, loadPrefs(store)))
  const [loadTools, setLoadTools] = useState<LoadTools | null>(null)
  useEffect(() => {
    savePrefs(store, load)
  }, [store, load])
  // 목록에서 사라진 모델은 고른 것에서 뺀다. 화면, 검사, 요청이 모두 이 값을 쓴다.
  const view = pruneForm(job, models)
  const [timed, setTimed] = useState(false)
  const [minutes, setMinutes] = useState('10')
  const [seconds, setSeconds] = useState('0')
  const [intervalText, setIntervalText] = useState('1')
  const [passwords, setPasswords] = useState<Record<number, string>>({})
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [activeId, setActiveId] = useState<number | null>(null)
  const [busyNotice, setBusyNotice] = useState(false)
  const [notStarted, setNotStarted] = useState<NoticeState | null>(null)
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

  const selected = devices.filter((device) => chosenIds.includes(device.id))
  const askPasswords = passwordDevices(selected)
  // 지금 칸의 시나리오 경로(부하 작업이고 파일을 쓸 때만). 안내가 맞는지 보는 데 쓴다.
  const scriptNow = jobKind === 'load' ? trimPath(currentPaths(load).scriptPath) : ''
  // 주소만 넣기의 값과 방식. 부하 작업일 때만 본다.
  const simpleNow = jobKind === 'load' ? JSON.stringify([load.useFile, load.simple]) : ''
  const nowContext: NoticeContext = { job: jobKind, chosen: chosenIds.join(','), script: scriptNow, simple: simpleNow, passwords }
  // 값이 바뀐 순간 안내를 지운다. 되돌려도 다시 나오지 않는다(화면을 그리면서 맞춘다).
  if (notStarted !== null && !sameNoticeContext(notStarted, nowContext)) {
    setNotStarted(null)
  }
  const notice = notStarted !== null && sameNoticeContext(notStarted, nowContext) ? notStarted : null

  // 측정 시작. allowMissing이면 연결하지 못한 장비가 있어도 작업을 시작하라는 뜻이다(사용자가 누른 경우만).
  async function startRun(allowMissing: boolean) {
    setError(null)
    setActiveId(null)
    setNotStarted(null)
    const useLlm = jobKind === 'llm'
    const useLoad = jobKind === 'load'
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
      // 도구가 없는 줄 모르고 시작해도 바로 받을 수 있게 내려받기 단추로 옮긴다
      const missingTool = toolProblem(load, loadTools)
      if (missingTool !== null) {
        setError(missingTool)
        document.getElementById(TOOL_DOWNLOAD_ID)?.focus()
        return
      }
      const loadError = validateLoadForm(load)
      if (loadError !== null) {
        setError(loadError)
        return
      }
      jobBody = buildLoadBody(load)
    }
    // 장비가 연결되지 않아도 막지 않는다. 작업이 있으면 서버가 작업 전에 멈추고 이유를 알려 준다.
    const form: RunFormValues = { name, intervalText, timed, minutes, seconds }
    const built = buildRunBody(form, selected, passwords, jobBody)
    if (!built.ok) {
      setError(built.error)
      return
    }
    const body: RunCreate = built.body
    if (allowMissing) {
      body.allow_missing_devices = true
    }
    const snapshot: NoticeContext = { job: jobKind, chosen: chosenIds.join(','), script: scriptNow, simple: simpleNow, passwords }
    setBusy(true)
    setBusyNotice(true)
    try {
      const run = await api.createRun(projectId, body)
      // 시작에 성공했을 때만 변수 값, 비밀번호, API 키를 비운다. 실패하면 값은 그대로 남는다.
      setLoad((current) => clearValues(current))
      setPasswords({})
      setJob((current) => ({ ...current, apiKeys: {} }))
      window.location.hash = routeHref({ name: 'run', id: run.id })
    } catch (caught) {
      const missing = notStartedOf(caught)
      if (missing !== null) {
        setNotStarted({ ...missing, ...snapshot })
      } else if (caught instanceof ApiError && caught.status === 409) {
        setError(caught.message)
        if (caught.message.includes('진행 중')) {
          const active = await api.activeRun().catch(() => null)
          setActiveId(active ? active.id : null)
        }
      } else if (!isConnectionError(caught)) {
        setError(messageOf(caught))
      }
    } finally {
      setBusy(false)
      setBusyNotice(false)
    }
  }

  return (
    <div hidden={!open}>
      <form
        onSubmit={(event: FormEvent) => {
          event.preventDefault()
          void startRun(false)
        }}
        className="start-form"
      >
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
                  checked={chosenIds.includes(device.id)}
                  onChange={(event) =>
                    onChosenChange(
                      event.target.checked
                        ? [...chosenIds.filter((id) => id !== device.id), device.id]
                        : chosenIds.filter((id) => id !== device.id),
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
          {jobKind === 'load' && <LoadJobPart value={load} onChange={setLoad} onTools={setLoadTools} />}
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

        {notice !== null && (
          <NotStartedNotice
            notice={notice}
            devices={devices}
            passwords={passwords}
            busy={busy}
            onRetry={() => void startRun(false)}
            onRunAnyway={() => void startRun(true)}
          />
        )}

        <div className="section-gap form-row">
          <button type="submit" className="primary" disabled={busy}>
            측정 시작
          </button>
          {jobKind === 'load' && !isSimple(load) && emptyValueNote(load.variables.filter((variable) => !variable.hide)) !== null && (
            <p role="status" className="note">
              {emptyValueNote(load.variables.filter((variable) => !variable.hide))}
            </p>
          )}
          {busyNotice && <span role="status"> 장비에 연결하는 중입니다. 최대 1분쯤 걸릴 수 있습니다.</span>}
        </div>
      </form>
    </div>
  )
}

// 연결하지 못한 장비가 있어 시작하지 않았을 때의 안내. 장비마다 이유를 보이고, 두 단추를 둔다.
// 처음 보는 서버면 지문을 보이고, 사용자가 누를 때만 수락한다. 수락해도 측정은 시작하지 않는다.
function NotStartedNotice({
  notice,
  devices,
  passwords,
  busy,
  onRetry,
  onRunAnyway,
}: {
  notice: NotStarted
  devices: Device[]
  passwords: Record<number, string>
  busy: boolean
  onRetry: () => void
  onRunAnyway: () => void
}) {
  const [acceptNote, setAcceptNote] = useState<Record<number, string>>({})
  const [accepting, setAccepting] = useState<number | null>(null)

  async function accept(device: NotStartedDevice, fingerprint: string) {
    const full = devices.find((item) => item.id === device.id)
    const body: { password?: string; accept_host_key: string } = { accept_host_key: fingerprint }
    if (full !== undefined && needsPassword(full)) {
      body.password = passwords[device.id] ?? ''
    }
    setAccepting(device.id)
    try {
      await api.checkDevice(device.id, body)
      setAcceptNote((list) => ({ ...list, [device.id]: '서버 지문을 수락하고 연결을 확인했습니다. 측정은 아직 시작하지 않았습니다.' }))
    } catch (caught) {
      setAcceptNote((list) => ({ ...list, [device.id]: isConnectionError(caught) ? '서버에 연결할 수 없습니다.' : messageOf(caught) }))
    } finally {
      setAccepting(null)
    }
  }

  return (
    <div className="warning section-gap" role="alert">
      <p>{notice.message}</p>
      <ul>
        {notice.devices.map((device) => (
          <li key={device.id}>
            {device.name}: {deviceReasonText(device)}
          </li>
        ))}
      </ul>
      {notice.devices
        .filter((device) => device.fingerprint !== null)
        .map((device) => {
          const full = devices.find((item) => item.id === device.id)
          const needsPw = full !== undefined && needsPassword(full)
          const pwMissing = needsPw && (passwords[device.id] ?? '') === ''
          return (
            <div key={device.id}>
              <p>
                장비 '{device.name}': 처음 접속하는 서버입니다. 서버 지문: <code>{device.fingerprint}</code>
              </p>
              <p>서버 관리자에게 받은 지문과 같은지 확인하세요. 같을 때만 아래 버튼을 누르세요.</p>
              {acceptNote[device.id] !== undefined ? (
                <p role="status">{acceptNote[device.id]}</p>
              ) : (
                <button
                  type="button"
                  onClick={() => void accept(device, device.fingerprint ?? '')}
                  disabled={busy || accepting !== null || pwMissing}
                >
                  지문이 같습니다
                </button>
              )}
              {pwMissing && <p className="note">비밀번호 칸에 비밀번호를 입력한 뒤 지문을 수락하세요.</p>}
            </div>
          )
        })}
      <p className="note">
        "서버 값 없이 진행"을 누르면 연결하지 못한 장비는 값 없이 측정하고, 측정 기록에 측정하지 못한 장비로 남습니다. 작업은 그대로 시작합니다.
      </p>
      <div className="form-row">
        <button type="button" onClick={onRetry} disabled={busy}>
          다시 시작
        </button>
        <button type="button" onClick={onRunAnyway} disabled={busy}>
          서버 값 없이 진행
        </button>
      </div>
    </div>
  )
}

function PasswordField({ device, value, onChange }: { device: Device; value: string; onChange: (value: string) => void }) {
  const id = useId()
  return (
    <div className="form-row">
      <label htmlFor={id}>{device.name} 비밀번호</label>
      <input id={id} type="password" autoComplete="new-password" value={value} onChange={(event) => onChange(event.target.value)} />
      {value === '' && <span className="note">{EMPTY_PASSWORD_NOTE}</span>}
    </div>
  )
}
