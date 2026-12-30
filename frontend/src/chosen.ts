// 새 측정 칸과 맵이 함께 쓰는 "고른 장비"의 계산(30단계 사이클 2, 3). 화면은 이 값을 보이기만 한다.
import type { Device } from './api'
import { needsSetup } from './map'

// 사용자가 직접 고르거나 뺀 장비만 기억한다(true면 고른 것, false면 뺀 것). 적지 않은 장비는 기본값을 따른다.
export type Touched = Record<number, boolean>

// 기본값: 접속 정보가 없는 장비는 고르지 않고, 나머지는 고른다. 사용자가 바꾼 것은 그 값을 따른다.
export function chosenIdsOf(devices: Device[], touched: Touched): number[] {
  return devices.filter((device) => touched[device.id] ?? !needsSetup(device)).map((device) => device.id)
}

// 바뀐 장비만 기억한다. 바뀌지 않은 장비는 기본값을 따르므로 나중에 설정을 마치면 골라진다.
export function touchedAfterChange(devices: Device[], before: number[], after: number[], touched: Touched): Touched {
  const next: Touched = { ...touched }
  for (const device of devices) {
    const was = before.includes(device.id)
    const now = after.includes(device.id)
    if (was !== now) {
      next[device.id] = now
    }
  }
  return next
}

// 이 PC가 아직 등록되지 않았는가. 등록되지 않았으면 새 측정 칸이 첫 줄에 이 PC를 고른 채로 보여 준다.
export function pcPendingOf(devices: Device[]): boolean {
  return !devices.some((device) => device.kind === 'windows')
}

// 측정 칸 요약의 "장비 N대": 고른 장비에 아직 등록하지 않은 이 PC가 고른 것이면 한 대를 더한다.
export function startCountOf(chosenIds: number[], pcPending: boolean, pcChosen: boolean): number {
  return chosenIds.length + (pcPending && pcChosen ? 1 : 0)
}

// 장비 탭으로 가는 단추는 장비가 이 PC뿐이거나 없을 때 줄 아래에 둔다.
export function onlyPcOrNone(devices: Device[]): boolean {
  return devices.every((device) => device.kind === 'windows')
}
