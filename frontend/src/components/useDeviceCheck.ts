import { useState } from 'react'
import { api, ApiError, type CheckResult, type Device } from '../api'
import { isConnectionError, messageOf } from '../errors'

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
export function useDeviceCheck(device: Device, onChecked: () => void) {
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<CheckResult | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [fingerprint, setFingerprint] = useState<string | null>(null)
  const [changed, setChanged] = useState(false)

  // accept가 null이면 처음 확인, 지문이면 그 지문을 수락하고 다시 확인한다.
  async function run(accept: string | null) {
    if (needsPassword(device) && password === '') {
      setError('비밀번호를 입력하세요.')
      return
    }
    setBusy(true)
    setError(null)
    setResult(null)
    const body: { password?: string; accept_host_key?: string } = {}
    if (needsPassword(device)) {
      body.password = password
    }
    if (accept !== null) {
      body.accept_host_key = accept
    }
    try {
      const next = await api.checkDevice(device.id, body)
      setResult(next)
      setFingerprint(null)
      setChanged(false)
      onChecked()
    } catch (caught) {
      const info = caught instanceof ApiError ? hostKeyInfo(caught) : null
      if (info?.code === 'changed_host_key') {
        setChanged(true)
        setFingerprint(null)
      } else if (info?.code === 'unknown_host_key' && info.fingerprint) {
        setChanged(false)
        setFingerprint(info.fingerprint)
      } else {
        // 지문 문제가 아니면 지문 안내는 없앤다. 지문은 이미 저장됐을 수 있다.
        setChanged(false)
        setFingerprint(null)
        setError(isConnectionError(caught) ? null : messageOf(caught))
      }
    } finally {
      setPassword('')
      setBusy(false)
    }
  }

  return { password, setPassword, busy, result, error, fingerprint, changed, run }
}

export type DeviceCheck = ReturnType<typeof useDeviceCheck>
