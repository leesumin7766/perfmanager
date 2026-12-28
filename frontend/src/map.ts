// 장비 맵의 계산. 화면 코드와 떼어 두어 vitest로 확인한다. 위치는 맵 너비와 높이에 대한 비율(0~1)이다.

import type { Device } from './api'

export type MapKind = 'windows' | 'linux' | 'vm'
export type MapStatus = 'connected' | 'not_connected' | 'unchecked' | 'needs_setup' | 'checking'

export const STALE_MS = 5 * 60 * 1000 // 마지막 확인이 이보다 오래되면 지금 상태처럼 보이지 않는다
export const CHECK_PARALLEL = 4 // 키를 쓰는 장비를 동시에 확인하는 최대 수
export const DRAG_THRESHOLD_PX = 5 // 이만큼 적게 움직이면 누른 것으로 본다
export const NUDGE_PX = 10 // 화살표 키 한 번에 옮기는 거리
export const SELF_DIAMETER = 80
export const DEVICE_DIAMETER = 60
export const ICON_FILL = 0.75 // 아이콘은 원 지름의 4분의 3을 채운다

// 장비의 맵 종류. Linux VM은 Linux와 측정 방식이 같고 아이콘만 다르다.
export function mapKindOf(device: Pick<Device, 'kind' | 'is_vm'>): MapKind {
  if (device.kind === 'windows') {
    return 'windows'
  }
  return device.is_vm ? 'vm' : 'linux'
}

export const KIND_LABEL: Record<MapKind, string> = { windows: 'Windows', linux: 'Linux', vm: 'VM (Linux)' }

export const STATUS_LABEL: Record<MapStatus, string> = {
  connected: '연결됨',
  not_connected: '연결 안 됨',
  unchecked: '확인 전',
  needs_setup: '설정 필요',
  checking: '확인하는 중',
}

// 접속 정보가 없어서 접속 확인을 할 수 없는 Linux 장비
export function needsSetup(device: Device): boolean {
  return device.kind === 'linux' && (!device.host || !device.username)
}

// 비밀번호를 써야 하는 장비(키 파일이 없다). 이 장비는 화면을 열 때 자동으로 확인하지 않는다.
export function usesPassword(device: Device): boolean {
  return device.kind === 'linux' && device.key_path === null
}

// fingerprintNeeded: 처음 보는 서버라서 지문을 확인해야 한다(장비를 누르면 바로 지문을 보인다)
// unknown: 서버와 연결이 끊겨 결과를 모른다. 장비는 연결 안 됨이 아니라 확인 전으로 보인다.
export type CheckOutcome = { ok: boolean; at: number; reason?: string; fingerprintNeeded?: boolean; unknown?: boolean }

// 장비마다 확인 상태. seq는 확인이 시작될 때마다 올라간다. 늦게 온 결과는 seq가 다르면 버린다.
export type CheckState = { seq: number; checking: boolean; outcome: CheckOutcome | null }
export type CheckStates = Record<number, CheckState>

export function startCheck(states: CheckStates, deviceId: number): { states: CheckStates; seq: number } {
  const current = states[deviceId] ?? { seq: 0, checking: false, outcome: null }
  const seq = current.seq + 1
  return { states: { ...states, [deviceId]: { seq, checking: true, outcome: current.outcome } }, seq }
}

// 결과를 적는다. 지금 확인 번호와 다르면(접속 정보가 바뀌었거나 새 확인이 시작됐다) 무시한다.
// outcome이 null이면 결과를 알 수 없다(서버에 연결하지 못했다). 그 장비는 확인 전으로 남는다.
export function finishCheck(
  states: CheckStates,
  deviceId: number,
  seq: number,
  outcome: CheckOutcome | null,
): CheckStates {
  const current = states[deviceId]
  if (!current || current.seq !== seq) {
    return states
  }
  return { ...states, [deviceId]: { seq, checking: false, outcome } }
}

// 화면에서 한 확인(장비 아래 칸의 연결 확인)의 결과를 바로 적는다. 진행 중인 자동 확인과 번호는 그대로다.
export function setOutcome(states: CheckStates, deviceId: number, outcome: CheckOutcome | null): CheckStates {
  const current = states[deviceId] ?? { seq: 0, checking: false, outcome: null }
  return { ...states, [deviceId]: { ...current, checking: false, outcome } }
}

// 접속 정보를 바꾸면 그 장비의 상태를 지운다. 이전 확인 결과가 늦게 와도 seq가 달라 버려진다.
export function resetCheck(states: CheckStates, deviceId: number): CheckStates {
  const current = states[deviceId] ?? { seq: 0, checking: false, outcome: null }
  return { ...states, [deviceId]: { seq: current.seq + 1, checking: false, outcome: null } }
}

export function statusOf(device: Device, state: CheckState | undefined, now: number): MapStatus {
  if (device.kind === 'windows') {
    return 'connected' // 내 PC는 이 프로그램이 켜진 PC라 따로 확인하지 않는다
  }
  if (needsSetup(device)) {
    return 'needs_setup'
  }
  if (state?.checking) {
    return 'checking'
  }
  const outcome = state?.outcome
  if (!outcome || outcome.unknown || now - outcome.at >= STALE_MS) {
    return 'unchecked'
  }
  return outcome.ok ? 'connected' : 'not_connected'
}

// 자동으로 다시 확인할 장비인가. 키를 쓰는 장비만 자동으로 확인한다. 비밀번호 장비는 눌러서 확인한다.
export function wantsAutoCheck(device: Device, state: CheckState | undefined, now: number): boolean {
  if (needsSetup(device) || usesPassword(device) || device.kind !== 'linux') {
    return false
  }
  if (state?.checking) {
    return false
  }
  return !state?.outcome || now - state.outcome.at >= STALE_MS
}

// 한 번에 최대 CHECK_PARALLEL대씩 고른다. 이미 확인 중인 장비는 셈에 넣지 않는다.
// "모두 연결 확인"으로 고른 시각 이후에 결과가 없는 장비도 이 목록에 든다(forcedSince가 null이면 없다).
export function wantsCheck(
  device: Device,
  state: CheckState | undefined,
  now: number,
  forcedSince: number | null,
): boolean {
  if (needsSetup(device) || usesPassword(device) || device.kind !== 'linux' || state?.checking) {
    return false
  }
  if (forcedSince !== null && (!state?.outcome || state.outcome.at < forcedSince)) {
    return true
  }
  return wantsAutoCheck(device, state, now)
}

// 최대 CHECK_PARALLEL대씩. 확인이 끝나면 다음 장비를 바로 이어서 고른다.
export function nextChecks(
  devices: Device[],
  states: CheckStates,
  now: number,
  forcedSince: number | null,
): number[] {
  const running = hasBusyCount(states)
  const slots = Math.max(0, CHECK_PARALLEL - running)
  return devices
    .filter((device) => wantsCheck(device, states[device.id], now, forcedSince))
    .slice(0, slots)
    .map((device) => device.id)
}

// 빈자리: 내 PC(가운데)를 둘러싸는 타원 위에서 고른다. 번갈아 좌우에 놓고, 원끼리와 가운데 원에서 70px 이상 떨어진 자리를 쓴다.
// 자리는 맵 크기(px)에 맞춰 계산하므로 좁은 화면에서도 겹치지 않는다. 결과는 0~1 비율이다.
export const SPOT_GAP_PX = 70
const SPOT_ANGLES = [30, -30, 150, -150, 90, -90, 60, -60, 120, -120, 0, 180, 45, -45, 135, -135, 15, -15, 165, -165, 75, -75, 105, -105]

export function clampPixel(ratio: { x: number; y: number }, size: { w: number; h: number }, radius: number) {
  return {
    x: Math.min(size.w - radius, Math.max(radius, ratio.x * size.w)),
    y: Math.min(size.h - radius, Math.max(radius, ratio.y * size.h)),
  }
}

// 원의 중심(px)을 맵 안에 들이고 비율로 바꾼다. 가장자리에 걸친 원은 이렇게 안으로 들인다.
export function clampRatioFor(center: { x: number; y: number }, size: { w: number; h: number }, radius: number) {
  const inside = clampPixel({ x: center.x / size.w, y: center.y / size.h }, size, radius)
  return { x: clamp01(inside.x / size.w), y: clamp01(inside.y / size.h) }
}

export function freeSpot(occupied: { x: number; y: number }[], size: { w: number; h: number } = { w: 640, h: 460 }) {
  const cx = size.w / 2
  const cy = size.h / 2
  // 넓은 화면에서도 고리가 양 끝까지 벌어지지 않게 가로 반지름은 280px까지만 쓴다
  const rx = Math.min(280, Math.max(0, size.w / 2 - 45))
  const ry = Math.max(0, size.h / 2 - 45)
  const taken = occupied.map((spot) => ({ x: spot.x * size.w, y: spot.y * size.h }))
  const far = (a: { x: number; y: number }, b: { x: number; y: number }) => Math.hypot(a.x - b.x, a.y - b.y)
  const center = { x: cx, y: cy }
  // 타원 위에서 가장 먼저 비는 자리. 안쪽 고리는 쓰지 않는다.
  for (const scale of [1, 1.35, 1.7]) {
    for (const angle of SPOT_ANGLES) {
      const radians = (angle * Math.PI) / 180
      const raw = { x: cx + rx * scale * Math.cos(radians), y: cy + ry * scale * Math.sin(radians) }
      const point = clampPixel({ x: raw.x / size.w, y: raw.y / size.h }, size, 30)
      if (far(point, center) >= SPOT_GAP_PX && taken.every((t) => far(point, t) >= SPOT_GAP_PX)) {
        return { x: point.x / size.w, y: point.y / size.h }
      }
    }
  }
  // 더 자리가 없으면 가장 덜 붐비는 곳을 고른다(겹치더라도 화면 밖으로 나가지는 않는다).
  let best = { x: 0.5, y: 0.9 }
  let bestGap = -1
  for (let i = 0; i < 40; i += 1) {
    const angle = (i / 40) * 2 * Math.PI
    const raw = { x: cx + rx * 1.7 * Math.cos(angle), y: cy + ry * 1.7 * Math.sin(angle) }
    const point = clampPixel({ x: raw.x / size.w, y: raw.y / size.h }, size, 30)
    const gap = Math.min(far(point, center), ...taken.map((t) => far(point, t)))
    if (gap > bestGap) {
      bestGap = gap
      best = { x: point.x / size.w, y: point.y / size.h }
    }
  }
  return best
}

export function clamp01(value: number): number {
  return Math.min(1, Math.max(0, value))
}

// 옮긴 뒤의 비율. delta는 픽셀, boxPx는 맵의 너비나 높이(픽셀)다.
export function nudgeRatio(ratio: number, deltaPx: number, boxPx: number): number {
  return clamp01(ratio + deltaPx / boxPx)
}

export function isDragStart(dx: number, dy: number): boolean {
  return Math.hypot(dx, dy) >= DRAG_THRESHOLD_PX
}

// 새 장비 이름: "Linux 1", "Linux 2" ... 기존 이름과 겹치지 않는다. VM도 같은 방식이다.
export function nextName(base: 'Linux' | 'VM', names: string[]): string {
  const taken = new Set(names.map((name) => name.toLowerCase()))
  let number = 1
  while (taken.has(`${base.toLowerCase()} ${number}`)) {
    number += 1
  }
  return `${base} ${number}`
}

// 두 원의 가장자리를 잇는 선의 끝점. center에서 target 방향으로 radius만큼 떨어진 점이다(픽셀).
export function edgePoint(center: { x: number; y: number }, target: { x: number; y: number }, radius: number) {
  const dx = target.x - center.x
  const dy = target.y - center.y
  const length = Math.hypot(dx, dy)
  if (length === 0) {
    return { x: center.x, y: center.y }
  }
  return { x: center.x + (dx / length) * radius, y: center.y + (dy / length) * radius }
}

export function lineEnds(
  a: { x: number; y: number },
  b: { x: number; y: number },
  radiusA: number,
  radiusB: number,
): { from: { x: number; y: number }; to: { x: number; y: number } } {
  return { from: edgePoint(a, b, radiusA), to: edgePoint(b, a, radiusB) }
}

// 팝업은 아이콘 위에 놓고, 위에 자리가 없으면 아래에 놓는다. 맵 밖으로 나가지 않게 가로를 맞춘다.
export function popupPlacement(
  anchor: { x: number; y: number; radius: number },
  popup: { w: number; h: number },
  box: { w: number; h: number },
): { left: number; top: number; above: boolean } {
  const above = anchor.y - anchor.radius - popup.h - 8 >= 0
  const top = above ? anchor.y - anchor.radius - popup.h - 8 : anchor.y + anchor.radius + 8
  const left = Math.min(Math.max(0, anchor.x - popup.w / 2), Math.max(0, box.w - popup.w))
  return { left, top: Math.min(Math.max(0, top), Math.max(0, box.h - popup.h)), above }
}

// 측정할 장비 몇 대 중 몇 대가 연결되었는지. 내 PC(Windows)는 연결된 것으로 센다.
export function summaryText(chosen: Device[], states: CheckStates, now: number): string {
  if (chosen.length === 0) {
    return '측정할 장비를 고르세요.'
  }
  const connected = chosen.filter((device) => statusOf(device, states[device.id], now) === 'connected').length
  return `측정할 장비 ${chosen.length}대 중 ${connected}대 연결됨`
}

// 팝업에 보이는 주소. 내 PC는 이 PC다. 접속 정보가 없으면 입력 전이라고 쓴다.
export function hostText(device: Device): string {
  return device.kind === 'windows' ? '이 PC' : device.host ?? '입력 전'
}

// 팝업의 마지막 확인 시각(없으면 대시)
export function checkedText(state: CheckState | undefined): string {
  const outcome = state?.outcome
  if (!outcome) {
    return '확인 전'
  }
  return new Date(outcome.at).toLocaleTimeString('ko-KR', { hour: '2-digit', minute: '2-digit', second: '2-digit' })
}

// 연결 선의 모양. 색만으로 구분하지 않도록 실선과 점선을 나눈다.
export function linkStyle(status: MapStatus): { dashed: boolean; tone: string } {
  switch (status) {
    case 'connected':
      return { dashed: false, tone: 'ok' }
    case 'not_connected':
      return { dashed: true, tone: 'bad' }
    case 'needs_setup':
      return { dashed: true, tone: 'warn' }
    case 'checking':
      return { dashed: true, tone: 'busy' }
    case 'unchecked':
      return { dashed: true, tone: 'idle' }
  }
}

// 표시 기호(SVG에서 그린다. 색과 함께 모양으로도 구분한다)
export const STATUS_MARK: Record<MapStatus, string> = {
  connected: 'check',
  not_connected: 'cross',
  unchecked: 'question',
  needs_setup: 'bang',
  checking: 'spin',
}

export function hasBusyCount(states: CheckStates): number {
  return Object.values(states).filter((state) => state.checking).length
}

export function passwordDeviceCount(devices: Device[]): number {
  return devices.filter((device) => usesPassword(device)).length
}

export function clampPlace(value: number | null | undefined, fallback: number): number {
  return value === null || value === undefined ? fallback : clamp01(value)
}

// 옮긴 자리(끌기, 화살표). base는 옮기기 시작 때 저장된 자리다. 그 뒤에 저장된 자리가 바뀌었으면
// (다른 곳에서 옮김) 옮긴 자리를 버리고 저장된 자리를 보인다.
export type Pending = { ratio: { x: number; y: number }; base: { x: number; y: number } }

export function effectivePosition(pending: Pending | undefined, stored: { x: number; y: number }) {
  if (!pending) {
    return stored
  }
  return pending.base.x === stored.x && pending.base.y === stored.y ? pending.ratio : stored
}

// "모두 연결 확인"을 눌렀을 때 알림. 확인할 키 장비가 없으면 그렇게 말한다. 비밀번호 장비는 따로 알린다.
export function checkAllMessage(keyedCount: number, passwordCount: number): string {
  const head = keyedCount === 0 ? '확인할 장비가 없습니다.' : '연결 확인을 시작했습니다. 최대 4대씩 확인합니다.'
  const passwordText = passwordCount > 0 ? `비밀번호를 쓰는 장비 ${passwordCount}대는 장비를 눌러 확인하세요.` : ''
  return [head, passwordText].filter((text) => text !== '').join(' ')
}

// 알림 자리에 무엇을 보일지: 삭제를 묻는 중이면 질문만, 아니면 알림 글이다.
export function visibleNotice<T>(question: T | null, notice: T | null): { kind: 'question' | 'notice'; value: T } | null {
  if (question !== null) {
    return { kind: 'question', value: question }
  }
  return notice === null ? null : { kind: 'notice', value: notice }
}

// 저장이 끝나 그 값이 목록으로 돌아온 옮긴 자리는 지운다. 아직 저장되지 않았거나 다시 옮기는 중인 자리는 둔다.
export function prunePending(
  pending: Record<number, Pending>,
  stored: Record<number, { x: number; y: number }>,
): Record<number, Pending> {
  const next: Record<number, Pending> = {}
  for (const [key, value] of Object.entries(pending)) {
    const id = Number(key)
    const saved = stored[id]
    if (saved && saved.x === value.ratio.x && saved.y === value.ratio.y) {
      continue
    }
    next[id] = value
  }
  return next
}
