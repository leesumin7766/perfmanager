import { useId, useState, type FormEvent } from 'react'
import { api, type Device, type DeviceCreate } from '../api'
import { formatBytes } from '../format'
import { messageOf } from '../errors'
import { ErrorText, Section } from './common'
import { CheckPanel } from './CheckPanel'
import { needsPassword, useDeviceCheck } from './useDeviceCheck'

const KIND_LABEL: Record<Device['kind'], string> = { windows: 'Windows', linux: 'Linux' }

export function DeviceSection({
  projectId,
  devices,
  onChanged,
  active = true,
}: {
  projectId: number
  devices: Device[]
  onChanged: () => void
  active?: boolean // 이 탭이 보이는 중인지. 숨기면 비밀번호를 지운다.
}) {
  // 등록 양식: 등록한 장비가 없으면 처음부터 열려 있다. 버튼으로 열고 닫는다.
  const [formOpen, setFormOpen] = useState<boolean | null>(null)
  const open = formOpen ?? devices.length === 0
  return (
    <Section title="장비">
      <div className="form-row">
        <button type="button" aria-expanded={open} onClick={() => setFormOpen(!open)}>
          {open ? '등록 닫기' : '장비 등록'}
        </button>
      </div>
      <DeviceForm projectId={projectId} devices={devices} onCreated={onChanged} hidden={!open} />
      {devices.length === 0 && <p>등록된 장비가 없습니다.</p>}
      {devices.length > 0 && (
        <div className="table-wrap section-gap">
          <table>
            <thead>
              <tr>
                <th scope="col">이름</th>
                <th scope="col">종류</th>
                <th scope="col">접속 정보</th>
                <th scope="col">전체 메모리</th>
                <th scope="col">작업</th>
              </tr>
            </thead>
            <tbody>
              {devices.map((device) => (
                <DeviceRow key={device.id} device={device} onChanged={onChanged} active={active} />
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Section>
  )
}

function DeviceForm({
  projectId,
  devices,
  onCreated,
  hidden,
}: {
  projectId: number
  devices: Device[]
  onCreated: () => void
  hidden: boolean
}) {
  const [name, setName] = useState('')
  const [kind, setKind] = useState<Device['kind']>('windows')
  const [host, setHost] = useState('')
  const [port, setPort] = useState('22')
  const [username, setUsername] = useState('')
  const [keyPath, setKeyPath] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const ids = {
    name: useId(),
    kind: useId(),
    host: useId(),
    port: useId(),
    username: useId(),
    key: useId(),
  }
  const windowsTaken = devices.some((device) => device.kind === 'windows')
  // Windows가 이미 있으면 Linux를 고른 것으로 본다.
  const shownKind: Device['kind'] = windowsTaken && kind === 'windows' ? 'linux' : kind

  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    const body: DeviceCreate = { name, kind: shownKind }
    if (shownKind === 'linux') {
      body.host = host
      body.port = Number(port)
      body.username = username
      if (keyPath !== '') {
        body.key_path = keyPath
      }
    }
    try {
      await api.createDevice(projectId, body)
      setName('')
      setHost('')
      setPort('22')
      setUsername('')
      setKeyPath('')
      onCreated()
    } catch (caught) {
      setError(messageOf(caught))
    } finally {
      setBusy(false)
    }
  }

  return (
    <form onSubmit={submit} className="form-grid section-gap" hidden={hidden}>
      <h3>장비 등록</h3>
      <ErrorText message={error} />
      <label htmlFor={ids.name}>이름</label>
      <input id={ids.name} value={name} onChange={(event) => setName(event.target.value)} required />
      <label htmlFor={ids.kind}>종류</label>
      <select id={ids.kind} value={shownKind} onChange={(event) => setKind(event.target.value as Device['kind'])}>
        <option value="windows" disabled={windowsTaken}>
          Windows{windowsTaken ? ' (이미 등록됨)' : ''}
        </option>
        <option value="linux">Linux</option>
      </select>
      {shownKind === 'linux' && (
        <>
          <label htmlFor={ids.host}>호스트</label>
          <input id={ids.host} value={host} onChange={(event) => setHost(event.target.value)} required />
          <label htmlFor={ids.port}>포트</label>
          <input
            id={ids.port}
            type="number"
            min={1}
            max={65535}
            value={port}
            onChange={(event) => setPort(event.target.value)}
          />
          <label htmlFor={ids.username}>사용자 이름</label>
          <input id={ids.username} value={username} onChange={(event) => setUsername(event.target.value)} required />
          <label htmlFor={ids.key}>SSH 키 파일 경로(선택)</label>
          <input id={ids.key} value={keyPath} onChange={(event) => setKeyPath(event.target.value)} />
        </>
      )}
      <div>
        <button type="submit" className="primary" disabled={busy}>
          등록
        </button>
      </div>
    </form>
  )
}

function DeviceRow({ device, onChanged, active }: { device: Device; onChanged: () => void; active: boolean }) {
  const [confirming, setConfirming] = useState(false)
  const [open, setOpen] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const check = useDeviceCheck(device, onChanged)
  // 탭을 옮기면 입력한 비밀번호를 지운다. 값은 화면 메모리에만 있다.
  // 보이는 상태가 바뀔 때 화면을 그리면서 맞춘다(효과로 상태를 바꾸지 않는다).
  const [wasActive, setWasActive] = useState(active)
  if (active !== wasActive) {
    setWasActive(active)
    if (!active) {
      check.setPassword('')
    }
  }

  async function remove() {
    setBusy(true)
    setError(null)
    try {
      await api.deleteDevice(device.id)
      onChanged()
    } catch (caught) {
      setError(messageOf(caught))
      setConfirming(false)
    } finally {
      setBusy(false)
    }
  }

  // 비밀번호가 필요 없으면 한 번 누르면 바로 확인한다. 필요하면 패널을 열어 입력받는다.
  function startCheck() {
    if (needsPassword(device)) {
      if (open) {
        check.setPassword('') // 패널을 닫으면 입력한 비밀번호를 지운다
      }
      setOpen(!open)
      return
    }
    setOpen(true)
    void check.run(null)
  }

  const access =
    device.kind === 'linux'
      ? device.host && device.username
        ? `${device.username}@${device.host}:${device.port ?? 22}${device.key_path ? ' (키)' : ' (비밀번호)'}`
        : '입력 전'
      : '-'

  return (
    <tr>
      <td className="long">{device.name}</td>
      <td>{KIND_LABEL[device.kind]}</td>
      <td className="long">{access}</td>
      <td>{formatBytes(device.mem_total_bytes)}</td>
      <td>
        <button type="button" onClick={startCheck} aria-expanded={open} disabled={check.busy} aria-label={`${device.name} 연결 확인`}>
          연결 확인
        </button>{' '}
        {confirming ? (
          <span className="confirm">
            <span>장비를 삭제할까요?</span>{' '}
            <button type="button" className="danger" onClick={remove} disabled={busy} aria-label={`${device.name} 삭제 확인`}>
              삭제 확인
            </button>{' '}
            <button type="button" onClick={() => setConfirming(false)} disabled={busy} aria-label={`${device.name} 삭제 취소`}>
              취소
            </button>
          </span>
        ) : (
          <button type="button" className="danger" onClick={() => setConfirming(true)} disabled={busy} aria-label={`${device.name} 삭제`}>
            삭제
          </button>
        )}
        <ErrorText message={error} />
        {open && <CheckPanel device={device} check={check} />}
      </td>
    </tr>
  )
}
