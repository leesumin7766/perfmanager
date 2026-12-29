// 24단계: 시작하기 전에 확인. 화면이 읽는 응답 모양과 안내를 여기 모은다. 규칙(연결, 검사)은 서버가 정한다.

import { ApiError } from './api'

export type NotStartedDevice = { id: number; name: string; reason: string; fingerprint: string | null }
export type NotStarted = { message: string; devices: NotStartedDevice[] }

// 409 devices_not_ready 응답을 읽는다. 다른 오류면 null이다.
// fingerprint는 처음 보는 서버일 때만 문자열이고, 나머지는 null이다(저장된 키와 다른 서버는 수락을 권하지 않는다).
export function notStartedOf(error: unknown): NotStarted | null {
  if (!(error instanceof ApiError) || error.status !== 409) {
    return null
  }
  const detail = error.detail as Record<string, unknown> | null
  if (detail === null || typeof detail !== 'object' || detail.code !== 'devices_not_ready') {
    return null
  }
  const message = typeof detail.message === 'string' ? detail.message : ''
  const raw: unknown[] = Array.isArray(detail.devices) ? detail.devices : []
  const devices: NotStartedDevice[] = []
  for (const item of raw) {
    if (item === null || typeof item !== 'object') {
      continue
    }
    const device = item as Record<string, unknown>
    if (typeof device.id !== 'number' || typeof device.name !== 'string') {
      continue
    }
    devices.push({
      id: device.id,
      name: device.name,
      reason: typeof device.reason === 'string' ? device.reason : '',
      fingerprint: typeof device.fingerprint === 'string' ? device.fingerprint : null,
    })
  }
  return { message, devices }
}

// 시나리오 확인 결과가 지금 칸의 값에 대한 것인지 가린다. 경로나 도구가 바뀌었으면 늦게 온 답은 버린다.
export function scriptCheckKey(tool: string, path: string): string {
  return `${tool}|${path}`
}

// 시작하지 못한 장비 수를 글자로 보인다(색만으로 알리지 않는다). 없으면 null이다.
export function notStartedNote(count: number | undefined): string | null {
  return count !== undefined && count > 0 ? `장비 ${count}대 측정 안 됨` : null
}
