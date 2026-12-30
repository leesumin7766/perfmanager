// 장비 설정 옆 칸(28단계 파트 C). 맵의 장비를 누르거나 목록의 이름을 누르면 연다. 이 PC는 SelfSheet다.
// 저장하고 연결 확인: 방금 저장한 값으로 확인한다. 비밀번호는 화면 상태에만 있고, 칸을 닫거나 성공하면 비운다.
import { useEffect, useId, useRef, useState, type FormEvent } from 'react'
import { api, type Device, type DevicePatch } from '../api'
import { messageOf } from '../errors'
import { formatBytes } from '../format'
import { usesPassword, type CheckState } from '../map'
import { afterSaveStep, connectionProblem, showSshHelp, sshHelpOf } from '../deviceRules'
import { splitAddress } from '../addressPaste'
import { fieldOfConnectionError } from '../connectionField'
import { toast } from './toastStore'
import { Alert, Badge, Field, Icon, Segmented, Sheet } from './ui'
import { useDeviceCheck } from './useDeviceCheck'

type OsKind = 'windows_remote' | 'linux' | 'mac'

export function DeviceSheet({
  device,
  state,
  measured,
  active,
  devices,
  onChanged,
  onConnectionChanged,
  onManualResult,
  onMeasuredChange,
  onAskDelete,
  onClose,
  fresh = false,
  onNewMeasure,
}: {
  device: Device
  state: CheckState | undefined
  measured: boolean
  fresh?: boolean // 장비 추가로 막 만든 장비: 주소부터 적고, 이름과 포트는 고급 설정에 접는다
  onNewMeasure?: () => void // 연결되면 이 장비만 골라 새 측정 칸을 연다
  active: boolean // 이 탭이 보이는 중인지. 숨기면 비밀번호를 지운다.
  devices: Device[]
  onChanged: () => void
  onConnectionChanged: (id: number) => void
  onManualResult: (id: number, ok: boolean, reason?: string, fingerprintNeeded?: boolean) => void
  onMeasuredChange: (on: boolean) => void
  onAskDelete: (device: Device) => void
  onClose: () => void
}) {
  const check = useDeviceCheck(
    device,
    () => onManualResult(device.id, true),
    (reason, fingerprintNeeded) => onManualResult(device.id, false, reason, fingerprintNeeded),
  )
  const [name, setName] = useState(device.name)
  const [host, setHost] = useState(device.host ?? '')
  const [port, setPort] = useState(String(device.port ?? 22))
  const [username, setUsername] = useState(device.username ?? '')
  const [keyPath, setKeyPath] = useState(device.key_path ?? '')
  const [nameEdited, setNameEdited] = useState(!fresh) // 새 장비의 이름은 고치기 전까지 주소를 따른다
  const hostRef = useRef<HTMLInputElement>(null)
  const keyListId = useId()
  const [keyPaths, setKeyPaths] = useState<string[]>([]) // 이 PC에서 찾은 개인 키 경로
  useEffect(() => {
    let cancelled = false
    api.sshKeys().then(
      (found) => {
        if (cancelled) {
          return
        }
        setKeyPaths(found.paths)
        // 키가 하나뿐이고 칸이 비었으면 채운다
        if (found.paths.length === 1) {
          setKeyPath((current) => (current === '' ? found.paths[0] : current))
        }
      },
      () => undefined,
    )
    return () => {
      cancelled = true
    }
  }, [])
  useEffect(() => {
    if (!fresh) {
      return
    }
    // 장비 추가 메뉴가 닫히며 초점을 되돌리므로, 그 뒤에 주소 칸으로 옮긴다
    const timer = window.setTimeout(() => hostRef.current?.focus(), 0)
    return () => window.clearTimeout(timer)
  }, [fresh])
  const [pasteError, setPasteError] = useState<string | null>(null) // 붙여 넣은 주소에 비밀번호가 들어 있을 때
  const [auth, setAuth] = useState<'password' | 'key'>(device.key_path ? 'key' : 'password')
  const [osKind, setOsKind] = useState<OsKind>(device.kind === 'windows' ? 'windows_remote' : (device.kind as OsKind))
  const [saving, setSaving] = useState(false)
  const [formError, setFormError] = useState<{ field: 'name' | 'port' | 'key' | null; text: string } | null>(null)

  // 처음 보는 서버를 자동 확인이 찾았으면, 열자마자 지문을 보여 준다(한 번만 확인한다). 비밀번호 장비는 칸에서 입력한다.
  const fingerprintNeeded = state?.outcome?.fingerprintNeeded === true
  const runCheck = check.run
  useEffect(() => {
    if (fingerprintNeeded && !usesPassword(device)) {
      const timer = window.setTimeout(() => void runCheck(null), 0)
      return () => window.clearTimeout(timer)
    }
    return undefined
  }, [fingerprintNeeded, device, runCheck])

  // 탭을 옮기면 입력한 비밀번호를 지운다.
  const setPassword = check.setPassword
  useEffect(() => {
    if (!active) {
      setPassword('')
    }
  }, [active, setPassword])

  async function save(event: FormEvent) {
    event.preventDefault()
    setFormError(null)
    const portNumber = Number(port)
    const problem = connectionProblem({
      name,
      takenNames: devices.filter((item) => item.id !== device.id).map((item) => item.name),
      port: portNumber,
      auth,
      keyPath,
    })
    if (problem !== null) {
      setFormError(problem)
      document.querySelector<HTMLElement>(`#device-form [data-field="${problem.field}"] input`)?.focus()
      return
    }
    const body: DevicePatch = {
      kind: osKind,
      name: name.trim(),
      port: portNumber,
      host: host.trim() === '' ? null : host.trim(),
      username: username.trim() === '' ? null : username.trim(),
      key_path: auth === 'key' ? keyPath.trim() : null,
    }
    setSaving(true)
    try {
      await api.updateDevice(device.id, body)
      onConnectionChanged(device.id)
      onChanged()
      const step = afterSaveStep({
        host: body.host ?? null,
        username: body.username ?? null,
        keyPath: body.key_path ?? null,
        password: check.password,
      })
      if (step === 'check') {
        void check.run(null, { ...device, ...body } as Device)
      } else if (step === 'needs_setup') {
        toast('저장했습니다. 연결하려면 주소와 사용자 이름이 필요합니다.')
      } else {
        toast('저장했습니다.')
      }
    } catch (caught) {
      setFormError({ field: null, text: messageOf(caught) })
    } finally {
      setSaving(false)
    }
  }

  async function copyCommand(command: string) {
    try {
      await navigator.clipboard.writeText(command)
      toast('명령을 복사했습니다.')
    } catch {
      toast('복사하지 못했습니다. 명령을 직접 선택해서 복사하세요.', 'bad')
    }
  }

  const outcome = state?.outcome ?? null
  const help = sshHelpOf(osKind)
  const passwordNeeded = auth === 'password'
  // 실패한 이유는 하나만 보인다: 방금 누른 확인의 이유, 없으면 자동 확인의 이유
  const failure =
    check.busy || check.result !== null || check.changed || check.fingerprint !== null || outcome?.unknown
      ? null
      : check.error ?? (outcome !== null && !outcome.ok && !outcome.fingerprintNeeded ? outcome.reason ?? '연결하지 못했습니다.' : null)
  const failureField = failure !== null ? fieldOfConnectionError(failure, auth === 'key') : null // 칸 아래에 잇는 연결 실패
  const passwordEmpty = check.password === ''

  const nameField = (
                <Field label="이름" error={formError?.field === 'name' ? formError.text : null} name="name">
                  {(control) => (
                    <input
                      {...control}
                      value={name}
                      onChange={(event) => {
                        setNameEdited(true)
                        setName(event.target.value)
                      }}
                    />
                  )}
                </Field>
  )
  const portField = (
                <Field label="포트" error={formError?.field === 'port' ? formError.text : failureField === 'port' ? failure : null} name="port">
                  {(control) => (
                    <input {...control} type="number" min={1} max={65535} value={port} onChange={(event) => setPort(event.target.value)} />
                  )}
                </Field>
  )
  return (
    <Sheet
      title={device.name}
      tag={device.is_vm ? <Badge>VM</Badge> : undefined}
      helpTopic="ssh"
      onClose={onClose}
      footer={
          <>
            <button type="button" className="danger" onClick={() => onAskDelete(device)}>
              <Icon name="trash" />
              삭제
            </button>
            <span className="spacer" />
            <button type="submit" form="device-form" className="primary" disabled={saving || check.busy}>
              {saving ? '저장 중…' : check.busy ? '확인 중…' : '저장하고 연결 확인'}
            </button>
          </>
      }
    >
        <div className="stack">
          {check.result !== null && (
            <div className="row" role="status">
              <Badge tone="ok">연결됨</Badge>
              <span>
                전체 메모리 {formatBytes(check.result.mem_total_bytes)}
                {check.result.clock_offset_sec !== undefined && ` · 서버와 PC의 시각 차이 ${check.result.clock_offset_sec.toFixed(3)}초`}
              </span>
            </div>
          )}
          {check.changed && (
            <Alert tone="bad" title="저장된 서버 키와 다릅니다. 서버가 바뀌었는지 확인하세요." />
          )}
          {check.fingerprint !== null && !check.changed && (
            <Alert
              tone="warn"
              title="처음 접속하는 서버입니다"
              actions={
                <button type="button" onClick={() => void check.run(check.fingerprint)} disabled={check.busy || (passwordNeeded && passwordEmpty)}>
                  지문이 같습니다
                </button>
              }
            >
              <span>
                서버 지문: <code>{check.fingerprint}</code>
              </span>
              <span>서버 관리자가 알려 준 지문과 같을 때만 수락하세요.</span>
              {passwordNeeded && passwordEmpty && <span>비밀번호 칸에 비밀번호를 입력한 뒤 수락하세요.</span>}
            </Alert>
          )}
          {failure !== null && failureField === null && (
            <Alert tone="bad" title={failure}>
              {showSshHelp(failure) && (
                <>
                  <span>{help.lead}</span>
                  {help.command !== undefined && (
                    <>
                      <code>{help.command}</code>
                      <div>
                        <button type="button" aria-label={`${device.name} SSH 명령 복사`} onClick={() => void copyCommand(help.command ?? '')}>
                          명령 복사
                        </button>
                      </div>
                    </>
                  )}
                </>
              )}
            </Alert>
          )}
          {formError !== null && formError.field === null && <Alert tone="bad" title={formError.text} />}

          <form id="device-form" className="stack" onSubmit={save}>
            <div className="fields">
              {!fresh && nameField}
              <div className="field os-field">
                <span className="label" aria-hidden="true">
                  OS
                </span>
                <Segmented<OsKind>
                  label="OS"
                  value={osKind}
                  options={[
                    { value: 'windows_remote', label: 'Windows' },
                    { value: 'linux', label: 'Linux' },
                    { value: 'mac', label: 'Mac' },
                  ]}
                  onChange={setOsKind}
                />
              </div>
              <Field label="주소" name="host" error={pasteError ?? (failureField === 'host' ? failure : null)}>
                {(control) => (
                  <input
                    {...control}
                    ref={hostRef}
                    value={host}
                    onChange={(event) => {
                      setPasteError(null)
                      setHost(event.target.value)
                      if (!nameEdited) {
                        setName(event.target.value)
                      }
                    }}
                    onPaste={(event) => {
                      // 접속 명령을 붙여 넣으면 사용자, 주소, 포트, 키 경로 칸으로 나눈다. 나눌 수 없으면 그대로 둔다.
                      const result = splitAddress(event.clipboardData.getData('text'))
                      if (result === null) {
                        return
                      }
                      event.preventDefault()
                      if (!result.ok) {
                        setPasteError(result.message)
                        return
                      }
                      setPasteError(null)
                      setHost(result.value.host)
                      if (result.value.port !== undefined) {
                        setPort(String(result.value.port))
                      }
                      if (result.value.user !== undefined) {
                        setUsername(result.value.user)
                      }
                      if (result.value.keyPath !== undefined) {
                        setKeyPath(result.value.keyPath)
                        setAuth('key')
                      }
                    }}
                    placeholder="예: 192.0.2.10 또는 root@192.0.2.10:2222"
                  />
                )}
              </Field>
              {!fresh && portField}
              <Field label="사용자 이름" name="username">
                {(control) => <input {...control} value={username} onChange={(event) => setUsername(event.target.value)} />}
              </Field>
            </div>
            <div className="field">
              <span className="label" aria-hidden="true">
                인증
              </span>
              <Segmented<'password' | 'key'>
                label="인증"
                value={auth}
                options={[
                  { value: 'password', label: '비밀번호' },
                  { value: 'key', label: 'SSH 키' },
                ]}
                onChange={setAuth}
              />
            </div>
            {auth === 'key' ? (
              <>
              <Field label="SSH 키 파일 경로" name="key" error={formError?.field === 'key' ? formError.text : failureField === 'key' ? failure : null}>
                {(control) => (
                  <input {...control} list={keyListId} value={keyPath} onChange={(event) => setKeyPath(event.target.value)} />
                )}
              </Field>
              <datalist id={keyListId}>
                {keyPaths.map((path) => (
                  <option key={path} value={path} />
                ))}
              </datalist>
              </>
            ) : (
              <Field label="로그인 비밀번호" name="password" error={failureField === 'password' ? failure : null}>
                {(control) => (
                  <input
                    {...control}
                    type="password"
                    autoComplete="new-password"
                    placeholder="비밀번호 (저장하지 않음)"
                    value={check.password}
                    onChange={(event) => check.setPassword(event.target.value)}
                  />
                )}
              </Field>
            )}
            {fresh && (
              <details className="more">
                <summary>고급 설정</summary>
                <div className="fields">
                  {nameField}
                  {portField}
                </div>
              </details>
            )}
            {onNewMeasure !== undefined && state?.outcome?.ok === true && (
              <button type="button" onClick={onNewMeasure}>
                이 장비로 새 측정
              </button>
            )}
            <label className="check">
              <input type="checkbox" checked={measured} onChange={(event) => onMeasuredChange(event.target.checked)} />
              이 장비를 측정에 넣기
            </label>
          </form>
        </div>
    </Sheet>
  )
}

// 이 PC의 옆 칸: 이름과 측정에 넣기. 아직 등록하지 않았으면 측정에 넣을 때 등록한다.
export function SelfSheet({
  device,
  measured,
  onMeasuredChange,
  onChanged,
  onClose,
}: {
  device: Device | null
  measured: boolean
  onMeasuredChange: (on: boolean) => void
  onChanged: () => void
  onClose: () => void
}) {
  const [name, setName] = useState(device?.name ?? '이 PC')
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  async function save(event: FormEvent) {
    event.preventDefault()
    if (device === null) {
      return
    }
    if (name.trim() === '') {
      setError('이름을 입력하세요.')
      return
    }
    setSaving(true)
    setError(null)
    try {
      await api.updateDevice(device.id, { name: name.trim() })
      onChanged()
      toast('저장했습니다.')
    } catch (caught) {
      setError(messageOf(caught))
    } finally {
      setSaving(false)
    }
  }

  return (
    <Sheet
      title={device?.name ?? '이 PC'}
      onClose={onClose}
      footer={
        device === null ? undefined : (
          <>
            <span className="spacer" />
            <button type="submit" form="self-form" className="primary" disabled={saving}>
              {saving ? '저장 중…' : '저장'}
            </button>
          </>
        )
      }
    >
      <form id="self-form" className="stack" onSubmit={save}>
        {device !== null && (
          <Field label="이름" name="name" error={error}>
            {(control) => <input {...control} value={name} onChange={(event) => setName(event.target.value)} />}
          </Field>
        )}
        <label className="check">
          <input type="checkbox" checked={measured} onChange={(event) => onMeasuredChange(event.target.checked)} />
          이 PC를 측정에 넣기
        </label>
      </form>
    </Sheet>
  )
}
