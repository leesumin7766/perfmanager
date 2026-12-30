// 표시 형식. 계산은 여기나 series.ts에서 하고, 화면 코드에서는 하지 않는다.


const UNITS = ['B', 'KB', 'MB', 'GB']

// 사용률: 소수점 한 자리와 %. 값이 없으면 -
export function formatPercent(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) {
    return '-'
  }
  return `${value.toFixed(1)}%`
}

// 바이트: 1024 단위, 소수점 한 자리. suffix는 '/s' 같은 뒤에 붙일 말
export function formatBytes(value: number | null | undefined, suffix = ''): string {
  if (value === null || value === undefined || Number.isNaN(value)) {
    return '-'
  }
  let scaled = value
  let index = 0
  while (Math.abs(scaled) >= 1024 && index < UNITS.length - 1) {
    scaled /= 1024
    index += 1
  }
  return `${scaled.toFixed(1)} ${UNITS[index]}${suffix}`
}

// 개수나 밀리초처럼 단위가 바이트가 아닌 값: 소수점 한 자리까지, 천 단위 쉼표. 없으면 -
export function formatCount(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) {
    return '-'
  }
  return value.toLocaleString('ko-KR', { maximumFractionDigits: 1 })
}

export function formatRate(value: number | null | undefined): string {
  return formatBytes(value, '/s')
}

// 길이: "1시간 2분 3초" 형식. 0이면 "0초"
export function formatDuration(totalSeconds: number): string {
  const seconds = Math.max(0, Math.floor(totalSeconds))
  const hours = Math.floor(seconds / 3600)
  const minutes = Math.floor((seconds % 3600) / 60)
  const rest = seconds % 60
  const parts: string[] = []
  if (hours > 0) {
    parts.push(`${hours}시간`)
  }
  if (hours > 0 || minutes > 0) {
    parts.push(`${minutes}분`)
  }
  parts.push(`${rest}초`)
  return parts.join(' ')
}

// 시각 문자열 "YYYY-MM-DD HH:MM:SS"는 그대로 보여 준다. 없으면 -
// 측정 상태: 색만으로 구분하지 않도록 글자를 쓴다.
export function statusLabel(status: string): string {
  switch (status) {
    case 'running':
      return '측정 중'
    case 'completed':
      return '완료'
    case 'failed':
      return '실패'
    default:
      return status
  }
}

export function dashIfEmpty(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === '') {
    return '-'
  }
  return String(value)
}

// "YYYY-MM-DD HH:MM:SS"를 PC 현지 시각으로 읽는다. 잘못된 형식이면 null
export function parseLocalTime(value: string): Date | null {
  const match = /^(\d{4})-(\d{2})-(\d{2}) (\d{2}):(\d{2}):(\d{2})$/.exec(value)
  if (!match) {
    return null
  }
  const [, year, month, day, hour, minute, second] = match
  return new Date(Number(year), Number(month) - 1, Number(day), Number(hour), Number(minute), Number(second))
}

// 측정하지 못한 항목을 코드 대신 한국어로 보여 준다.
export const METRIC_LABELS: Record<string, string> = {
  cpu_percent: 'CPU 사용률',
  mem_percent: '메모리 사용률',
  disk_read_bytes_per_sec: '디스크 읽기',
  disk_write_bytes_per_sec: '디스크 쓰기',
  net_recv_bytes_per_sec: '네트워크 수신',
  net_sent_bytes_per_sec: '네트워크 송신',
  llm_first_token_sec: '첫 글자까지',
  llm_total_sec: '전체 응답 시간',
  llm_output_tokens: '출력 토큰',
  llm_input_tokens: '입력 토큰',
  llm_tokens_per_sec: '생성 속도',
  llm_load_sec: '모델 불러오기',
  load_requests_per_sec: '초당 요청 수',
  load_response_avg_ms: '초별 평균 응답 시간', // 통계 표의 평균은 초별 평균들의 평균이다. 전체 평균은 요약과 부하 결과에 있다
  load_response_p95_ms: '초별 95백분위 응답 시간', // 통계 표의 값은 초별 95백분위들의 평균이다. 전체 95백분위는 부하 결과에 있다
  load_error_percent: '실패율',
  load_users: '동시 사용자 수',
}

export function metricLabel(metric: string): string {
  return METRIC_LABELS[metric] ?? metric
}

// 초 단위 값: 10초 미만은 소수점 둘째 자리, 그 밖은 첫째 자리. 없으면 -
// 0.1초보다 짧은 값은 ms로 보인다(10ms 미만은 소수 한 자리, 그 이상은 정수). 정확히 0은 "0초"다.
export function formatSeconds(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) {
    return '-'
  }
  if (value === 0) {
    return '0초'
  }
  const magnitude = Math.abs(value)
  if (magnitude < 0.1) {
    const ms = magnitude * 1000
    return `${value < 0 ? '-' : ''}${ms < 10 ? ms.toFixed(1) : Math.round(ms).toString()}ms`
  }
  return `${value < 10 ? value.toFixed(2) : value.toFixed(1)}초`
}

// 장비 이름 옆에 붙이는 종류. perfmanager 자체 사용량은 따로 적는다.
// 대상의 표시 이름. 종류마다 따로 정하고, 모르는 종류는 Linux로 보지 않고 종류 그대로 보인다.
export function targetLabel(target: { name: string; kind: string }): string {
  switch (target.kind) {
    case 'self':
      return 'perfmanager 자체 사용량'
    case 'windows':
    case 'windows_remote':
      return `${target.name} (Windows)`
    case 'linux':
      return `${target.name} (Linux)`
    case 'mac':
      return `${target.name} (Mac)`
    case 'llm':
      return `${target.name} (LLM)`
    case 'load':
      return `${target.name} (부하 도구)`
    default:
      return `${target.name} (${target.kind || '알 수 없는 종류'})`
  }
}

// 통계 값의 표시 형식. 값이 없으면 -
export function formatMetricValue(metric: string, value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) {
    return '-'
  }
  if (metric.endsWith('_percent')) {
    return formatPercent(value)
  }
  if (metric.endsWith('_bytes_per_sec')) {
    return formatRate(value)
  }
  if (metric === 'llm_tokens_per_sec') {
    return `${value.toFixed(1)} 토큰/초`
  }
  if (metric === 'llm_output_tokens' || metric === 'llm_input_tokens') {
    return `${Math.round(value)}개`
  }
  if (metric.startsWith('llm_')) {
    return formatSeconds(value)
  }
  return String(value)
}

// 부하 결과 값. 요청 수와 실패 수는 정수, 실패율은 %, 밀리초는 소수점 둘째 자리까지.
export function formatLoadField(field: string, value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) {
    return '-'
  }
  if (field === 'failure_percent') {
    return formatPercent(value)
  }
  if (field === 'count' || field === 'failed') {
    return Math.round(value).toLocaleString('ko-KR')
  }
  if (field === 'rps') {
    return formatCount(value)
  }
  return value.toLocaleString('ko-KR', { maximumFractionDigits: 2 })
}

// 부하 결과 차이: 부호를 붙이고 반올림하면 0이 되는 값에는 부호를 붙이지 않는다.
export function formatLoadDiff(field: string, diff: number | null | undefined): string {
  if (diff === null || diff === undefined || Number.isNaN(diff)) {
    return '-'
  }
  const digits = field === 'failure_percent' ? 1 : field === 'count' || field === 'failed' ? 0 : 2
  const rounded = Number(diff.toFixed(digits))
  const sign = rounded > 0 ? '+' : rounded < 0 ? '-' : ''
  const body = Math.abs(rounded).toLocaleString('ko-KR', { maximumFractionDigits: digits })
  return field === 'failure_percent' ? `${sign}${body}%p` : `${sign}${body}`
}

// 차이: 사용률은 %p, 바이트는 단위를 맞춘다. 반올림하면 0이 되는 값에는 부호를 붙이지 않는다.
// 입력은 반올림 전 값이다.
export function formatDiff(metric: string, diff: number | null): string {
  if (diff === null || Number.isNaN(diff)) {
    return '-'
  }
  if (metric.endsWith('_percent')) {
    const rounded = Number(diff.toFixed(1))
    const sign = rounded > 0 ? '+' : rounded < 0 ? '-' : ''
    return `${sign}${Math.abs(rounded).toFixed(1)}%p`
  }
  if (metric.startsWith('llm_') && metric.endsWith('_sec')) {
    const text = formatSeconds(Math.abs(diff))
    return diff === 0 ? text : `${diff > 0 ? '+' : '-'}${text}`
  }
  const text = formatRate(Math.abs(diff))
  if (text === formatRate(0)) {
    return text
  }
  return `${diff > 0 ? '+' : '-'}${text}`
}

// 증감률: 소수점 한 자리와 %. 기준이 0이면 -
export function formatPercentChange(percent: number | null): string {
  if (percent === null || Number.isNaN(percent)) {
    return '-'
  }
  const rounded = Number(percent.toFixed(1))
  const sign = rounded > 0 ? '+' : rounded < 0 ? '-' : ''
  return `${sign}${Math.abs(rounded).toFixed(1)}%`
}

// 가로축 눈금용 짧은 경과 시간. 0인 앞뒤 단위는 뺀다: "0초", "30초", "1분 30초", "2시간", "2시간 30분".
// 마우스를 올렸을 때의 값은 formatDuration을 쓴다.
export function formatElapsedTick(totalSeconds: number): string {
  const seconds = Math.max(0, Math.round(totalSeconds))
  const units = [Math.floor(seconds / 3600), Math.floor((seconds % 3600) / 60), seconds % 60]
  const labels = ['시간', '분', '초']
  const first = units.findIndex((value) => value > 0)
  if (first < 0) {
    return '0초'
  }
  let last = units.length - 1
  while (units[last] === 0) {
    last -= 1
  }
  const parts: string[] = []
  for (let index = first; index <= last; index += 1) {
    parts.push(`${units[index]}${labels[index]}`)
  }
  return parts.join(' ')
}

// 멈춘 측정이 어디까지 잰 것인지(사이클 42): "6초까지", 1분이 넘으면 "3분 20초까지".
export function interruptedUntilText(seconds: number): string {
  const whole = Math.max(0, Math.round(seconds))
  if (whole < 60) {
    return `${whole}초까지`
  }
  const minutes = Math.floor(whole / 60)
  const rest = whole % 60
  return rest === 0 ? `${minutes}분까지` : `${minutes}분 ${rest}초까지`
}

// 끊긴 장비의 값이 어디까지 있는지(사이클 40): 평균 옆에 "2분까지"처럼 짧게 보인다.
export function shortUntilText(seconds: number): string {
  if (Math.round(seconds) < 60) {
    return `${Math.max(1, Math.round(seconds))}초까지`
  }
  return `${Math.max(1, Math.round(seconds / 60))}분까지`
}
