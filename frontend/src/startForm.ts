// 28단계 파트 B: 측정 시작 양식의 순수 판단. 오류 문장을 어느 칸에 잇는지, 고급 설정을 펼쳐야 하는지 정한다.
// 문장은 검사 함수(load.ts, llm.ts, runRequest.ts, startCheck.ts)가 만든 것을 그대로 쓴다. 여기서는 문장으로 칸을 찾는다.

export type FieldKey =
  | 'name'
  | 'interval'
  | 'idleBefore'
  | 'idleAfter'
  | 'duration'
  | 'devices'
  | 'model'
  | 'prompt'
  | 'repeat'
  | 'maxTokens'
  | 'temperature'
  | 'timeout'
  | 'external'
  | 'key'
  | 'tool'
  | 'toolPath'
  | 'script'
  | 'url'
  | 'users'
  | 'seconds'
  | 'think'
  | 'rest'
  | 'variables'
  | 'confirm'
  | 'target'

export type FieldErrors = Partial<Record<FieldKey, string>>

// 화면 위에서 아래 순서. 오류가 여러 칸에 있으면 초점은 이 순서로 가장 앞의 칸에 간다.
export const SCREEN_ORDER: FieldKey[] = [
  'tool', 'toolPath', 'model', 'prompt', 'repeat', 'maxTokens', 'temperature', 'timeout', 'key', 'external',
  'script', 'url', 'users', 'seconds', 'think', 'rest', 'target', 'variables', 'devices', 'name', 'duration', 'interval', 'idleBefore', 'idleAfter', 'confirm',
]

export function firstFieldOf(keys: FieldKey[]): FieldKey | null {
  return SCREEN_ORDER.find((key) => keys.includes(key)) ?? null
}

// 고친 칸의 오류만 지운다. 나머지 칸의 오류는 그대로 둔다.
export function clearFieldError(errors: FieldErrors, key: FieldKey): FieldErrors {
  const next: FieldErrors = { ...errors }
  delete next[key]
  return next
}

// 접힌 고급 설정 안에 있는 칸. 오류가 여기 있으면 고급 설정을 펼치고 초점을 옮긴다.
export const ADVANCED_FIELDS: FieldKey[] = ['interval', 'idleBefore', 'idleAfter', 'maxTokens', 'temperature', 'timeout', 'toolPath', 'target']

// 칸 순서대로 맞춘다. 더 구체적인 문장을 먼저 본다(예: "도구 경로"는 "도구"보다 먼저).
// 사용자가 지은 이름(변수, 모델)이 들어가는 문장은 맨 앞에서 가린다. 이름 때문에 다른 칸으로 가지 않는다.
const RULES: [string, FieldKey][] = [
  ['API 키', 'key'],
  ['변수', 'variables'],
  ['측정 이름', 'name'],
  ['측정 시간', 'duration'],
  ['측정 간격', 'interval'],
  ['시작 전 유휴', 'idleBefore'],
  ['종료 전 유휴', 'idleAfter'],
  ['측정할 장비', 'devices'],
  ['출력 토큰', 'maxTokens'],
  ['temperature', 'temperature'],
  ['답변 제한 시간', 'timeout'],
  ['외부 서버', 'external'],
  ['도구 경로', 'toolPath'],
  ['내려받기', 'tool'],
  ['부하 도구', 'tool'],
  ['시나리오 파일', 'script'],
  ['시험할 주소', 'url'],
  ['주소는', 'url'],
  ['동시 접속자', 'users'],
  ['시험 시간', 'seconds'],
  ['측정 사이 쉬는 시간', 'rest'], // 먼저 맞춰야 '쉬는 시간' 규칙에 걸리지 않는다
  ['요청 사이 쉬는 시간', 'think'],
  ['쉬는 시간', 'think'],
  ['대상 이름', 'target'],
  ['부하를 줘도', 'confirm'],
  ['모델을', 'model'],
  ['질문은', 'prompt'],
  ['반복 횟수', 'repeat'],
]

// 오류 문장이 어느 칸의 것인지. 알 수 없으면 null이고, 그때는 양식 위쪽의 알림에 둔다.
export function fieldOfError(message: string): FieldKey | null {
  for (const [text, key] of RULES) {
    if (message.includes(text)) {
      return key
    }
  }
  return null
}

export function inAdvanced(key: FieldKey): boolean {
  return ADVANCED_FIELDS.includes(key)
}

// 종류 선택지. 값은 화면 상태의 값이다(load는 도구 이름으로 나뉜다).
export const START_KINDS = [
  { value: 'none', label: '장비만' },
  { value: 'load', label: '부하 테스트' },
  { value: 'llm', label: 'LLM 응답 비교' },
] as const

export type StartKind = (typeof START_KINDS)[number]['value']

// 측정 시간을 묻는 방식(30단계 사이클 4). 주소 방식의 부하는 시험 시간이 곧 측정 시간이라 묻지 않는다.
export type TimeMode = 'hidden' | 'devices' | 'scenario' | 'llm'

// kind는 칸의 종류(장비만, LLM, 부하)다. jmeterAddress는 JMeter를 주소 방식으로 고른 것이다.
export function timeModeOf(kind: 'none' | 'llm' | 'load', jmeterAddress: boolean): TimeMode {
  if (kind === 'llm') {
    return 'llm'
  }
  if (kind === 'none') {
    return 'devices'
  }
  return jmeterAddress ? 'hidden' : 'scenario'
}

// 선택지의 글자. hidden이면 칸을 보이지 않는다.
export const TIME_OPTIONS: Record<Exclude<TimeMode, 'hidden'>, { direct: string; timed: string }> = {
  devices: { direct: '직접 종료', timed: '시간 지정' },
  scenario: { direct: '시나리오가 끝날 때까지', timed: '시간 지정' },
  llm: { direct: '답변이 끝날 때까지', timed: '시간 지정' },
}

// duration_sec을 보내는가. 칸이 보이고 "시간 지정"을 골랐을 때만 보낸다.
export function sendsDuration(mode: TimeMode, timed: boolean): boolean {
  return mode !== 'hidden' && timed
}

function timeText(minutes: number, seconds: number): string {
  return [minutes > 0 ? `${minutes}분` : '', seconds > 0 || minutes === 0 ? `${seconds}초` : ''].filter(Boolean).join(' ')
}

// 요약 한 줄: "장비 2대 · 직접 종료", 시간을 지정했으면 "10분". 장비가 없으면 장비를 뺀다.
// untimed는 시간을 지정하지 않았을 때의 글자다(시나리오와 LLM은 끝날 때까지).
export function summaryLine(
  deviceCount: number,
  timed: boolean,
  minutes: string,
  seconds: string,
  untimed: string = '직접 종료',
): string {
  const parts: string[] = []
  if (deviceCount > 0) {
    parts.push(`장비 ${deviceCount}대`)
  }
  const time = timeText(Number(minutes) || 0, Number(seconds) || 0)
  parts.push(timed ? time : untimed)
  return parts.join(' · ')
}

// 주소 방식 부하의 요약: "장비 1대 · 접속자 10명 · 1분"
export function addressSummaryLine(deviceCount: number, users: number, durationSec: number): string {
  const parts: string[] = []
  if (deviceCount > 0) {
    parts.push(`장비 ${deviceCount}대`)
  }
  parts.push(`접속자 ${users}명`)
  parts.push(timeText(Math.floor(durationSec / 60), durationSec % 60))
  return parts.join(' · ')
}

// 시간 지정의 빠른 고르기(30단계 사이클 5). 값은 선택지의 값이다. 직접 입력은 분, 초 칸을 보인다.
export const TIME_PRESETS: { value: string; label: string; minutes: number }[] = [
  { value: '1', label: '1분', minutes: 1 },
  { value: '5', label: '5분', minutes: 5 },
  { value: '10', label: '10분', minutes: 10 },
  { value: '30', label: '30분', minutes: 30 },
  { value: '60', label: '1시간', minutes: 60 },
]
export const CUSTOM_TIME = 'custom'
export const DEFAULT_TIME_CHOICE = '5'

// 선택지를 고르면 분, 초를 바꾼다. 직접 입력은 지금 값을 그대로 둔다.
export function applyTimeChoice(choice: string, minutes: string, seconds: string): { minutes: string; seconds: string } {
  const preset = TIME_PRESETS.find((item) => item.value === choice)
  if (preset === undefined) {
    return { minutes, seconds }
  }
  return { minutes: String(preset.minutes), seconds: '0' }
}

// 브라우저에 기억하는 시작 설정(이름, 비밀번호, 질문은 기억하지 않는다).
export const START_PREFS_KEY = 'perfmanager.start.prefs'

export type StartPrefs = { timed: boolean; time: string; minutes: string; seconds: string; intervalText: string }

type PrefsStore = { getItem(key: string): string | null; setItem(key: string, value: string): void }

const TIME_CHOICES = [...TIME_PRESETS.map((item) => item.value), CUSTOM_TIME]

// 저장된 값이 맞지 않으면 null이다. 맞는 값만 쓴다.
export function restoreStartPrefs(raw: string | null): StartPrefs | null {
  if (raw === null) {
    return null
  }
  try {
    const record: unknown = JSON.parse(raw)
    if (typeof record !== 'object' || record === null) {
      return null
    }
    const item = record as Record<string, unknown>
    const text = (key: string) => (typeof item[key] === 'string' ? (item[key] as string) : null)
    const time = text('time')
    const minutes = text('minutes')
    const seconds = text('seconds')
    const intervalText = text('intervalText')
    if (typeof item.timed !== 'boolean' || time === null || !TIME_CHOICES.includes(time) || minutes === null || seconds === null || intervalText === null) {
      return null
    }
    return { timed: item.timed, time, minutes, seconds, intervalText }
  } catch {
    return null
  }
}

// 저장소를 읽지 못하면(개인 정보 보호 설정 등) 조용히 null이다.
export function loadStartPrefs(store: PrefsStore | undefined): StartPrefs | null {
  try {
    return restoreStartPrefs(store ? store.getItem(START_PREFS_KEY) : null)
  } catch {
    return null
  }
}

export function saveStartPrefs(store: PrefsStore | undefined, prefs: StartPrefs): void {
  try {
    const { timed, time, minutes, seconds, intervalText } = prefs
    store?.setItem(START_PREFS_KEY, JSON.stringify({ timed, time, minutes, seconds, intervalText }))
  } catch {
    // 저장하지 못해도 측정은 된다
  }
}
