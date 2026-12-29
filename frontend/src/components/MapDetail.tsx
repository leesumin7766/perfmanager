// 맵 아래 칸: 고른 장비의 설정. 내 PC는 등록과 측정 선택, Linux와 VM은 이름, 측정 선택, 접속 정보와 연결 확인이다.
// 연결 확인과 비밀번호, 지문 수락은 장비 탭과 같은 훅(useDeviceCheck)과 패널(CheckPanel)을 쓴다.

import { useEffect, useId, useRef, useState, type FormEvent } from 'react'
import { api, type Device, type DevicePatch } from '../api'
import { isConnectionError, messageOf } from '../errors'
import { KIND_LABEL, STATUS_LABEL, mapKindOf, needsSetup, usesPassword, type CheckState, type MapStatus } from '../map'
import { CheckPanel } from './CheckPanel'
import { useDeviceCheck } from './useDeviceCheck'

const INSTALL_COMMAND = 'sudo apt install openssh-server'

export function MapDetail({
  selected,
  selfSelected,
  windowsDevice,
  onWindowsMeasured,
  status,
  state,
  measured,
  active,
  chosenIds,
  onChosenChange,
  devices,
  onChanged,
  onNotice,
  onConnectionChanged,
  onManualResult,
}: {
  selected: Device | null
  selfSelected: boolean
  windowsDevice: Device | null
  onWindowsMeasured: (on: boolean) => void // 내 PC 측정 여부(맵과 목록이 같이 쓴다)
  status: MapStatus | null
  state: CheckState | undefined
  measured: boolean
  active: boolean
  chosenIds: number[]
  onChosenChange: (ids: number[]) => void
  devices: Device[]
  onChanged: () => void
  onNotice: (text: string | null) => void
  onConnectionChanged: (id: number) => void
  onManualResult: (id: number, ok: boolean, reason?: string, fingerprintNeeded?: boolean) => void
}) {
  const toggleChosen = (id: number, on: boolean) =>
    onChosenChange(on ? [...chosenIds.filter((value) => value !== id), id] : chosenIds.filter((value) => value !== id))

  if (selfSelected) {
    return (
      <section className="map-detail" aria-label="내 PC 설정">
        <h2>내 PC</h2>
        <p>perfmanager가 켜진 PC입니다. 측정하지 않아도 됩니다.</p>
        <label className="check">
          <input
            type="checkbox"
            checked={windowsDevice !== null && chosenIds.includes(windowsDevice.id)}
            onChange={(event) => onWindowsMeasured(event.target.checked)}
          />{' '}
          이 PC를 측정에 넣기
        </label>
        <p className="note">끄면 측정할 장비에서만 빠집니다. 등록은 지우지 않습니다.</p>
      </section>
    )
  }

  if (!selected) {
    return (
      <section className="map-detail" aria-label="장비 설정">
        <p className="note">장비를 누르면 여기에서 설정합니다.</p>
      </section>
    )
  }

  return (
    <section className="map-detail" aria-label={`${selected.name} 설정`}>
      <LinuxDetail
        key={selected.id}
        device={selected}
        status={status ?? 'unchecked'}
        state={state}
        measured={measured}
        active={active}
        onMeasuredChange={(on) => toggleChosen(selected.id, on)}
        onChanged={onChanged}
        onNotice={onNotice}
        onConnectionChanged={onConnectionChanged}
        onManualResult={onManualResult}
        takenNames={devices.filter((item) => item.id !== selected.id).map((item) => item.name)}
      />
    </section>
  )
}

function LinuxDetail({
  device,
  status,
  state,
  measured,
  active,
  onMeasuredChange,
  onChanged,
  onNotice,
  onConnectionChanged,
  onManualResult,
  takenNames,
}: {
  device: Device
  status: MapStatus
  state: CheckState | undefined
  measured: boolean
  active: boolean
  onMeasuredChange: (on: boolean) => void
  onChanged: () => void
  onNotice: (text: string | null) => void
  onConnectionChanged: (id: number) => void
  onManualResult: (id: number, ok: boolean, reason?: string, fingerprintNeeded?: boolean) => void
  takenNames: string[]
}) {
  const check = useDeviceCheck(
    device,
    () => onManualResult(device.id, true),
    (reason, fingerprintNeeded) => onManualResult(device.id, false, reason, fingerprintNeeded),
  )
  // 자동 확인이 처음 보는 서버를 찾았으면, 장비를 누르는 순간 지문을 보여 준다(한 번만 확인한다).
  const fingerprintNeeded = state?.outcome?.fingerprintNeeded === true
  const askedOnce = useRef(false)
  const runCheck = check.run
  useEffect(() => {
    if (fingerprintNeeded && !askedOnce.current && !usesPassword(device)) {
      askedOnce.current = true
      const timer = window.setTimeout(() => void runCheck(null), 0)
      return () => window.clearTimeout(timer)
    }
    return undefined
  }, [fingerprintNeeded, device, runCheck])
  const [name, setName] = useState(device.name)
  const [host, setHost] = useState(device.host ?? '')
  const [port, setPort] = useState(String(device.port ?? 22))
  const [username, setUsername] = useState(device.username ?? '')
  const [keyPath, setKeyPath] = useState(device.key_path ?? '')
  const [saving, setSaving] = useState(false)
  const [formOpen, setFormOpen] = useState(needsSetup(device))
  const [formError, setFormError] = useState<string | null>(null)
  const [savedNote, setSavedNote] = useState<string | null>(null)
  const ids = { name: useId(), host: useId(), port: useId(), username: useId(), key: useId(), password: useId(), measure: useId() }
  const kind = mapKindOf(device)

  // 탭을 옮기면 비밀번호를 지운다(연결 확인 패널의 입력). 효과는 active가 바뀔 때만 본다.
  const setPassword = check.setPassword
  useEffect(() => {
    if (!active) {
      setPassword('')
    }
  }, [active, setPassword])

  async function saveName() {
    const next = name.trim()
    if (next === '' || next === device.name) {
      setName(device.name)
      return
    }
    if (takenNames.includes(next)) {
      setName(device.name)
      onNotice(`같은 이름의 장비가 이미 있습니다. 다른 이름을 고르세요.`)
      return
    }
    try {
      await api.updateDevice(device.id, { name: next })
      onNotice(null)
      onChanged()
    } catch (caught) {
      setName(device.name)
      onNotice(isConnectionError(caught) ? null : messageOf(caught))
    }
  }

  // "저장하고 연결 확인": 저장한 뒤 방금 저장한 값으로 바로 확인한다. 비밀번호를 비우면 저장만 한다.
  async function saveConnection(event: FormEvent) {
    event.preventDefault()
    setFormError(null)
    setSavedNote(null)
    const portNumber = Number(port)
    if (!Number.isInteger(portNumber) || portNumber < 1 || portNumber > 65535) {
      setFormError('포트는 1부터 65535까지 입력하세요.')
      return
    }
    const body: DevicePatch = {
      host: host.trim() === '' ? null : host.trim(),
      port: portNumber,
      username: username.trim() === '' ? null : username.trim(),
      key_path: keyPath.trim() === '' ? null : keyPath.trim(),
    }
    setSaving(true)
    try {
      await api.updateDevice(device.id, body)
      onConnectionChanged(device.id)
      onChanged()
      const next: Device = { ...device, ...body }
      if (body.host === null || body.username === null) {
        setSavedNote('저장했습니다. 주소와 사용자 이름을 입력하면 연결을 확인합니다.')
      } else if (body.key_path === null && check.password === '') {
        setSavedNote('저장했습니다. 비밀번호를 입력하면 연결을 확인합니다.')
      } else {
        setSavedNote('저장했습니다.')
        void check.run(null, next)
      }
    } catch (caught) {
      setFormError(isConnectionError(caught) ? null : messageOf(caught))
    } finally {
      setSaving(false)
    }
  }

  async function copyCommand() {
    try {
      await navigator.clipboard.writeText(INSTALL_COMMAND)
      onNotice(null)
    } catch {
      onNotice('복사하지 못했습니다. 명령을 직접 선택해서 복사하세요.')
    }
  }

  return (
    <div className="linux-detail">
      <div className="form-row">
        <label htmlFor={ids.name}>이름</label>
        <input
          id={ids.name}
          value={name}
          onChange={(event) => setName(event.target.value)}
          onBlur={() => void saveName()}
          onKeyDown={(event) => {
            if (event.key === 'Enter') {
              event.preventDefault()
              void saveName()
            }
          }}
        />
        <span>{KIND_LABEL[kind]}</span>
      </div>
      <p>
        상태: <strong>{STATUS_LABEL[status]}</strong>
        {status === 'needs_setup' && ' 접속 정보를 입력하면 연결을 확인합니다.'}
        {status === 'not_connected' && state?.outcome?.reason && ` 이유: ${state.outcome.reason}`}
      </p>
      <label className="check" htmlFor={ids.measure}>
        <input id={ids.measure} type="checkbox" checked={measured} onChange={(event) => onMeasuredChange(event.target.checked)} />{' '}
        이 장비를 측정
      </label>

      <details open={formOpen} onToggle={(event) => setFormOpen(event.currentTarget.open)}>
        <summary>접속 정보와 연결 확인</summary>
        <ol className="setup-steps">
          <li>
            상대 장비에 SSH 서버가 켜져 있는지 확인하세요. Ubuntu에서는 이 명령으로 켭니다:{' '}
            <code>{INSTALL_COMMAND}</code>{' '}
            <button type="button" onClick={() => void copyCommand()}>
              명령 복사
            </button>
          </li>
          <li>주소와 계정을 입력하세요. SSH 키 파일의 경로를 넣거나, 비밀번호는 확인할 때만 입력합니다.</li>
          <li>저장하고 연결 확인을 누르고, 서버 지문이 맞으면 수락하세요.</li>
        </ol>
        <p className="note">
          이 프로그램은 상대 장비에 아무것도 설치하지 않습니다. SSH 서버는 직접 켜야 합니다. 측정할 때만 vmstat을 읽습니다.
        </p>
        <form onSubmit={saveConnection} className="start-form">
          <div className="form-grid">
            <label htmlFor={ids.host}>주소</label>
            <input id={ids.host} value={host} onChange={(event) => setHost(event.target.value)} placeholder="예: 192.0.2.10" />
            <label htmlFor={ids.port}>포트</label>
            <input id={ids.port} type="number" min={1} max={65535} value={port} onChange={(event) => setPort(event.target.value)} />
            <label htmlFor={ids.username}>사용자 이름</label>
            <input id={ids.username} value={username} onChange={(event) => setUsername(event.target.value)} />
            <label htmlFor={ids.key}>SSH 키 파일 경로(비우면 비밀번호)</label>
            <input id={ids.key} value={keyPath} onChange={(event) => setKeyPath(event.target.value)} />
            {keyPath.trim() === '' && (
              <>
                <label htmlFor={ids.password}>로그인 비밀번호(저장하지 않습니다)</label>
                <input
                  id={ids.password}
                  type="password"
                  autoComplete="new-password"
                  value={check.password}
                  onChange={(event) => check.setPassword(event.target.value)}
                />
              </>
            )}
          </div>
          {formError && <p className="error" role="alert">{formError}</p>}
          <button type="submit" disabled={saving}>
            저장하고 연결 확인
          </button>
          {savedNote !== null && <span role="status"> {savedNote}</span>}
        </form>
      </details>

      {/* 맵에서는 "연결 확인 실행"을 두지 않는다. 확인은 위의 "저장하고 연결 확인"으로 하고, 지문 수락과 결과만 여기 보인다. */}
      <CheckPanel device={device} check={check} showRun={false} />
    </div>
  )
}
