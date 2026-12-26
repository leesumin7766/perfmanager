import { useId, useState, type FormEvent } from 'react'
import { api, ApiError, type Device, type RunCreate } from '../api'
import { ErrorText } from './common'
import { messageOf, isConnectionError } from '../errors'
import { routeHref } from '../route'
import { needsPassword } from './useDeviceCheck'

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

export function RunStartForm({ projectId, devices }: { projectId: number; devices: Device[] }) {
  const [name, setName] = useState('')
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
    if (selected.length === 0) {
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
    const body: RunCreate = { name: name.trim(), device_ids: selected.map((device) => device.id), interval_sec: intervalSec }
    if (durationSec !== undefined) {
      body.duration_sec = durationSec
    }
    if (Object.keys(passwordsToSend).length > 0) {
      body.passwords = passwordsToSend
    }
    setBusy(true)
    setBusyNotice(true)
    try {
      const run = await api.createRun(projectId, body)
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
      setBusy(false)
      setBusyNotice(false)
    }
  }

  return (
    <>
      {hostKey && <HostKeyNotice notice={hostKey} devices={devices} />}
    <form onSubmit={submit} className="start-form">
      <ErrorText message={error} />
      {activeId !== null && (
        <p>
          진행 중인 측정으로 가기: <a href={routeHref({ name: 'run', id: activeId })}>측정 보기</a>
        </p>
      )}

      <div className="form-grid">
        <label htmlFor={ids.name}>측정 이름</label>
        <input id={ids.name} value={name} onChange={(event) => setName(event.target.value)} required />

        <span>장비</span>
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

      {askPasswords.map((device) => (
        <PasswordField
          key={device.id}
          device={device}
          value={passwords[device.id] ?? ''}
          onChange={(value) => setPasswords((list) => ({ ...list, [device.id]: value }))}
        />
      ))}

      <div className="section-gap">
        <button type="submit" disabled={busy}>
          측정 시작
        </button>
        {busyNotice && <span role="status"> 장비에 연결하는 중입니다. 최대 1분쯤 걸릴 수 있습니다.</span>}
      </div>
    </form>
    </>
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
