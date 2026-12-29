import { useState } from 'react'
import { api, ApiError, type CheckResult, type Device } from '../api'
import { isConnectionError, messageOf } from '../errors'
import { keepPasswordAfterFailure } from '../checkRules'

type HostKeyInfo = { code: string; fingerprint?: string }

// 409 객체 detail에서 서버 키 문제인지 읽는다. 아니면 null
function hostKeyInfo(error: ApiError): HostKeyInfo | null {
  const detail = error.detail
  if (detail && typeof detail === 'object' && 'code' in detail && typeof detail.code === 'string') {
    const fingerprint = 'fingerprint' in detail && typeof detail.fingerprint === 'string' ? detail.fingerprint : undefined
    return { code: detail.code, fingerprint }
  }
  return null
}

export function needsPassword(device: Device): boolean {
  return device.kind === 'linux' && device.key_path === null
}

// 연결 확인의 상태. 비밀번호는 여기 상태에만 있고, 요청이 끝나면 비운다.
// onFailed는 실패한 이유를 알린다(맵의 연결 상태를 '연결 안 됨'으로 바꾸는 데 쓴다). 연결 문제 자체는 알리지 않는다.
export function useDeviceCheck(device: Device, onChecked: () => void, onFailed?: (reason: string, fingerprintNeeded?: boolean) => void) {
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<CheckResult | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [fingerprint, setFingerprint] = useState<string | null>(null)
  const [changed, setChanged] = useState(false)

  // accept가 null이면 처음 확인, 지문이면 그 지문을 수락하고 다시 확인한다.
  // target은 방금 저장한 접속 정보다(부모가 다시 읽기 전이어도 그 값으로 확인한다). 없으면 장비 그대로다.
  // 비밀번호는 성공하면 지운다. 처음 보는 서버라 지문을 물을 때는 남겨 두어 지문을 수락할 때 다시 묻지 않는다.
  async function run(accept: string | null, target: Device = device) {
    if (needsPassword(target) && password === '') {
      setError('비밀번호를 입력하세요.')
      return
    }
    setBusy(true)
    setError(null)
    setResult(null)
    const body: { password?: string; accept_host_key?: string } = {}
    if (needsPassword(target)) {
      body.password = password
    }
    if (accept !== null) {
      body.accept_host_key = accept
    }
    // 성공하면 지운다. 실패하면 규칙대로 남긴다(저장된 키와 다른 서버만 지운다).
    let keepPassword = false
    try {
      const next = await api.checkDevice(target.id, body)
      setResult(next)
      setFingerprint(null)
      setChanged(false)
      setPassword('')
      onChecked()
    } catch (caught) {
      const info = caught instanceof ApiError ? hostKeyInfo(caught) : null
      keepPassword = keepPasswordAfterFailure(info?.code ?? null)
      if (info?.code === 'changed_host_key') {
        setChanged(true)
        setFingerprint(null)
        onFailed?.('저장된 서버 키와 다릅니다.')
      } else if (info?.code === 'unknown_host_key' && info.fingerprint) {
        setChanged(false)
        setFingerprint(info.fingerprint)
        onFailed?.('처음 접속하는 서버입니다. 지문을 수락하세요.', true)
      } else {
        // 지문 문제가 아니면 지문 안내는 없앤다. 지문은 이미 저장됐을 수 있다.
        setChanged(false)
        setFingerprint(null)
        setError(isConnectionError(caught) ? null : messageOf(caught))
        if (!isConnectionError(caught)) {
          onFailed?.(messageOf(caught))
        }
      }
    } finally {
      if (!keepPassword) {
        setPassword('')
      }
      setBusy(false)
    }
  }

  return { password, setPassword, busy, result, error, fingerprint, changed, run }
}

export type DeviceCheck = ReturnType<typeof useDeviceCheck>
