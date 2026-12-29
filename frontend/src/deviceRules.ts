// 28단계 파트 C: 장비와 모델 화면의 순수 판단. 화면은 이 결과대로 보이기만 한다(테스트한다).
import type { Device, DeviceLink } from './api'
import type { MapStatus } from './map'
import { isConnected } from './kinds'

// "장비 추가" 메뉴의 항목. pc는 이 PC다. VM은 접속하는 장비(Linux로 만든 뒤 OS는 장비 시트에서 고른다).
export type AddKind = 'pc' | 'windows' | 'linux' | 'mac' | 'vm'

export const ADD_LABEL: Record<AddKind, string> = { pc: '이 PC', windows: 'Windows', linux: 'Linux', mac: 'Mac', vm: 'VM' }

// 메뉴 항목. 이 PC는 이미 있으면 뺀다.
export function addMenuKinds(hasWindows: boolean): AddKind[] {
  const rest: AddKind[] = ['windows', 'linux', 'mac', 'vm']
  return hasWindows ? rest : ['pc', ...rest]
}

// 접속하는 장비가 연결 못 했을 때 보이는 SSH 안내. OS마다 다르다. command가 없으면 복사 단추도 없다.
export type SshHelp = { lead: string; command?: string }

export function sshHelpOf(kind: string): SshHelp {
  if (kind === 'windows_remote') {
    return {
      lead: '관리자 PowerShell에서 실행하세요(Windows에서 SSH 서버 켜기):',
      command: 'Add-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0; Set-Service sshd -StartupType Automatic; Start-Service sshd',
    }
  }
  if (kind === 'mac') {
    return { lead: '시스템 설정 > 일반 > 공유 > 원격 로그인을 켜세요.' }
  }
  return { lead: '서버에서 SSH를 켜는 명령(Ubuntu):', command: 'sudo apt install openssh-server' }
}

const LEGEND_ORDER: MapStatus[] = ['connected', 'not_connected', 'unchecked', 'needs_setup', 'checking']

// 범례: 지금 맵에 있는 상태만 보인다.
export function legendStatuses(present: MapStatus[]): MapStatus[] {
  const set = new Set(present)
  return LEGEND_ORDER.filter((status) => set.has(status))
}

// 장비 칸을 저장하기 전에 볼 문제: 이름, 같은 이름, 포트, 키 경로. 없으면 null이다.
type DeviceProblem = { field: 'name' | 'port' | 'key'; text: string }

export function connectionProblem(input: {
  name: string
  takenNames: string[]
  port: number
  auth: 'password' | 'key'
  keyPath: string
}): DeviceProblem | null {
  const name = input.name.trim()
  if (name === '') {
    return { field: 'name', text: '이름을 입력하세요.' }
  }
  if (input.takenNames.includes(name)) {
    return { field: 'name', text: '같은 이름의 장비가 이미 있습니다. 다른 이름을 고르세요.' }
  }
  if (!Number.isInteger(input.port) || input.port < 1 || input.port > 65535) {
    return { field: 'port', text: '포트는 1부터 65535까지 입력하세요.' }
  }
  // 비워 두면 비밀번호 인증으로 저장되므로 막는다
  if (input.auth === 'key' && input.keyPath.trim() === '') {
    return { field: 'key', text: 'SSH 키 파일 경로를 입력하세요.' }
  }
  return null
}

// 저장한 뒤 할 일. 주소나 사용자 이름이 없으면 설정을 더 해야 하고, 키나 비밀번호가 있으면 바로 확인하고,
// 비밀번호를 비웠으면 저장만 한다.
type AfterSave = 'needs_setup' | 'check' | 'saved'

export function afterSaveStep(input: { host: string | null; username: string | null; keyPath: string | null; password: string }): AfterSave {
  if (input.host === null || input.username === null) {
    return 'needs_setup'
  }
  if (input.keyPath !== null || input.password !== '') {
    return 'check'
  }
  return 'saved'
}

// SSH 서버 켜는 법을 보일지. 서버에 닿지 못했을 때만 맞는 안내다
// (비밀번호, 키, 지문 문제나, 접속은 됐는데 OS, 권한, 명령이 맞지 않는 때에는 보이지 않는다).
export function showSshHelp(reason: string): boolean {
  return !/비밀번호|인증|키|지문|OS를 확인|성능 카운터|perl|vmstat|메모리를 읽지|값을 하나도/.test(reason)
}

// 목록 아래의 선. 한쪽 장비가 없으면(지워졌으면) 그 선은 보이지 않는다.
export function linkRows(links: DeviceLink[], devices: Device[]): { id: number; a: string; b: string }[] {
  const names = new Map(devices.map((device) => [device.id, device.name]))
  const rows: { id: number; a: string; b: string }[] = []
  for (const link of links) {
    const a = names.get(link.a_id)
    const b = names.get(link.b_id)
    if (a !== undefined && b !== undefined) {
      rows.push({ id: link.id, a, b })
    }
  }
  return rows
}

// 목록 칸을 보일지: 선이 있거나 이을 장비가 둘 이상일 때만 선의 카드를 보인다.
export function showLinkCard(links: DeviceLink[], devices: Device[]): boolean {
  return linkRows(links, devices).length > 0 || devices.filter((device) => isConnected(device.kind)).length >= 2
}

// 모델 줄의 상태: 확인 전, 연결됨, 실패. 확인 결과가 없으면 확인 전이다.
type ModelStatus = 'unchecked' | 'connected' | 'failed'

export function modelStatus(result: { ok: boolean } | null | undefined): ModelStatus {
  if (result === null || result === undefined) {
    return 'unchecked'
  }
  return result.ok ? 'connected' : 'failed'
}

// 키가 필요한 모델은 연결 확인 전에 키를 묻는다(키 칸 하나짜리 대화 상자). 키는 화면 메모리에만 둔다.
export function needsKeyForCheck(model: { needs_key: boolean }): boolean {
  return model.needs_key
}
