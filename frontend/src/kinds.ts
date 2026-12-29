// 장비 종류의 판단. 화면과 계산이 종류를 나누는 곳은 모두 이 파일을 쓴다(종류를 직접 비교하지 않는다).
// 종류: windows(이 PC), windows_remote(원격 Windows), linux, mac. VM은 종류가 아니라 is_vm 표시다.
// 측정 대상의 종류는 장비 종류에 self(자체 사용량), llm(LLM 모델), load(부하 테스트)를 더한다.

export type DeviceKind = 'windows' | 'windows_remote' | 'linux' | 'mac'
export type TargetKind = DeviceKind | 'self' | 'llm' | 'load'

// 접속하는 장비: 주소와 계정으로 SSH에 들어간다. VM 표시는 이 종류에만 붙는다.
export const CONNECTED_KINDS: readonly DeviceKind[] = ['linux', 'windows_remote', 'mac']

// 장비 전체: 접속하는 장비와 이 PC
export const DEVICE_KINDS: readonly DeviceKind[] = ['windows', ...CONNECTED_KINDS]

// 측정 중에 값이 바로 나오는 장비(이 PC와 같은 방식). Linux는 측정이 끝난 뒤 가져온다.
export const STREAMING_KINDS: readonly DeviceKind[] = ['windows', 'windows_remote', 'mac']

export function isConnected(kind: string): boolean {
  return (CONNECTED_KINDS as readonly string[]).includes(kind)
}

export function isDevice(kind: string): boolean {
  return (DEVICE_KINDS as readonly string[]).includes(kind)
}

export function isStreaming(kind: string): boolean {
  return (STREAMING_KINDS as readonly string[]).includes(kind)
}

// 화면에 쓰는 종류 이름. 이 PC와 원격 Windows는 둘 다 Windows다(장비 이름으로 구분한다).
export const KIND_NAME: Record<string, string> = {
  windows: 'Windows',
  windows_remote: 'Windows',
  linux: 'Linux',
  mac: 'Mac',
  self: 'perfmanager',
  llm: 'LLM 모델',
  load: '부하 도구',
}

// 메모리를 세는 기준. 같은 기준이면 그대로 견줄 수 있다(이 PC와 원격 Windows는 같다).
export function memoryBasis(kind: string): 'windows' | 'linux' | 'mac' | null {
  if (kind === 'windows' || kind === 'windows_remote') {
    return 'windows'
  }
  if (kind === 'linux' || kind === 'mac') {
    return kind
  }
  return null
}

// 메모리 값이 계산 기준이 다른 장비에 둘 이상 있는가(함께 보면 주의 문장을 붙인다).
export function mixedMemoryBasis(sides: { kind: string; hasMemory: boolean }[]): boolean {
  const bases = new Set(sides.filter((side) => side.hasMemory).map((side) => memoryBasis(side.kind)))
  bases.delete(null)
  return bases.size >= 2
}

// 측정 대상의 종류별 이름. 장비는 "이름 (종류)"로 쓴다.
export function targetKindName(kind: string): string {
  return KIND_NAME[kind] ?? kind
}
