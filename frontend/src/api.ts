// 서버 요청과 응답 형식. 비밀번호는 요청 본문에만 실리고 여기서 저장하지 않는다.

import type { IdleStage } from './idle'

export const CONNECTION_LOST = '서버에 연결할 수 없습니다. perfmanager가 켜져 있는지 확인하세요.'

export class ApiError extends Error {
  readonly status: number
  readonly detail: unknown

  constructor(status: number, message: string, detail: unknown) {
    super(message)
    this.status = status
    this.detail = detail
  }
}

export type Project = {
  id: number
  name: string
  created_at: string
}

export type Device = {
  id: number
  project_id: number
  name: string
  kind: 'windows' | 'linux' | 'windows_remote' | 'mac'
  host: string | null
  port: number | null
  username: string | null
  key_path: string | null
  mem_total_bytes: number | null
  created_at: string
  is_vm: boolean
  map_x: number | null // 맵 가로 위치(0~1). null이면 화면이 자리를 정한다
  map_y: number | null
}

type DeviceCreate = {
  name: string
  kind: 'windows' | 'linux' | 'windows_remote' | 'mac'
  host?: string
  port?: number
  username?: string
  key_path?: string
  is_vm?: boolean // 접속하는 장비(linux, windows_remote, mac)만. 이 PC는 보내면 422다
  map_x?: number
  map_y?: number
}

// 보낸 항목만 바뀐다. kind는 접속하는 장비끼리만 바뀐다(측정 중이면 409). is_vm은 바꿀 수 없다.
export type DevicePatch = {
  kind?: 'linux' | 'windows_remote' | 'mac'
  name?: string
  host?: string | null
  port?: number | null
  username?: string | null
  key_path?: string | null
  map_x?: number | null
  map_y?: number | null
}

export type DeviceLink = { id: number; a_id: number; b_id: number }

export type CheckResult = {
  ok: boolean
  mem_total_bytes: number
  missing_metrics: string[]
  clock_offset_sec?: number
}

type CheckBody = {
  password?: string
  accept_host_key?: string
}

// 서버의 detail은 문자열, 목록([{loc, msg, type}]), 객체({code, message, ...}) 세 가지다.
// 모두 한국어 문장으로 바꾼다. 객체나 [object Object]가 화면에 나오면 안 된다.
const FIELD_LABELS: Record<string, string> = {
  name: '이름',
  kind: '종류',
  host: '호스트',
  port: '포트',
  username: '사용자 이름',
  key_path: 'SSH 키 파일 경로',
  device_ids: '장비',
  interval_sec: '측정 간격',
  duration_sec: '측정 시간',
  passwords: '비밀번호',
  password: '비밀번호',
  accept_host_key: '서버 지문',
  force: '강제 종료',
  base_url: '주소',
  api: '종류',
  model: '모델 이름',
  needs_key: 'API 키 필요 여부',
  model_ids: '모델',
  prompts: '질문',
  repeat: '반복 횟수',
  max_tokens: '최대 출력 토큰',
  temperature: 'temperature',
  timeout_sec: '답변 제한 시간',
  allow_external: '외부 서버 확인',
  api_keys: 'API 키',
}

export function detailMessage(detail: unknown): string {
  if (typeof detail === 'string') {
    return detail
  }
  if (Array.isArray(detail)) {
    const lines = detail
      .map((item) => {
        if (!item || typeof item !== 'object' || !('msg' in item)) {
          return ''
        }
        const message = String(item.msg)
        const loc = 'loc' in item && Array.isArray(item.loc) ? item.loc : []
        const field = loc.length > 0 ? String(loc[loc.length - 1]) : ''
        const label = FIELD_LABELS[field]
        return label ? `${label}: ${message}` : message
      })
      .filter((line) => line !== '')
    return lines.length > 0 ? lines.join('\n') : '입력값을 확인하세요.'
  }
  if (detail && typeof detail === 'object' && 'message' in detail && typeof detail.message === 'string') {
    return detail.message
  }
  return '요청을 처리하지 못했습니다.'
}

// 연결 상태를 화면에 알리기 위한 구독. 요청이 연결되면 true, 안 되면 false를 보낸다.
type ConnectionListener = (online: boolean) => void
const connectionListeners = new Set<ConnectionListener>()

export function subscribeConnection(listener: ConnectionListener): () => void {
  connectionListeners.add(listener)
  return () => {
    connectionListeners.delete(listener)
  }
}

function reportConnection(online: boolean): void {
  connectionListeners.forEach((listener) => listener(online))
}

// 요청을 보내고 응답 머리를 받는다. 연결이 안 되면 연결 실패로 알린다.
// 화면을 떠나 취소한 요청(AbortError)은 연결 문제가 아니므로 그대로 던진다.
const RETRY_DELAY_MS = 300

// 연결 오류(요청이 서버에 닿지 않음)일 때만 다시 보낸다. 읽기(GET)는 한 번 더, 쓰기는 다시 보내지 않는다(두 번 저장되는 것을 막는다).
async function send(method: string, path: string, body?: unknown, signal?: AbortSignal): Promise<Response> {
  const attempts = method === 'GET' ? 2 : 1
  for (let attempt = 0; attempt < attempts; attempt += 1) {
    if (attempt > 0) {
      await new Promise((resolve) => setTimeout(resolve, RETRY_DELAY_MS))
    }
    try {
      const response = await fetch(path, {
        method,
        headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
        body: body === undefined ? undefined : JSON.stringify(body),
        signal,
      })
      reportConnection(true)
      return response
    } catch (caught) {
      if (signal?.aborted) {
        throw caught
      }
    }
  }
  reportConnection(false)
  throw new ApiError(0, CONNECTION_LOST, null)
}

// 실패 응답 본문에서 detail을 꺼내 한국어 문장으로 만든다. 본문이 JSON이 아니면 일반 안내다.
function errorFrom(status: number, text: string): ApiError {
  let data: unknown = null
  if (text !== '') {
    try {
      data = JSON.parse(text)
    } catch {
      data = null
    }
  }
  const detail = data && typeof data === 'object' && 'detail' in data ? data.detail : null
  return new ApiError(status, detailMessage(detail), detail)
}

async function request<T>(method: string, path: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  const response = await send(method, path, body, signal)
  const text = await response.text()
  if (!response.ok) {
    throw errorFrom(response.status, text)
  }
  let data: unknown = null
  if (text !== '') {
    try {
      data = JSON.parse(text)
    } catch {
      data = null
    }
  }
  return data as T
}

const DEFAULT_FILE_NAME = 'perfmanager.xlsx'

// Content-Disposition에서 파일 이름을 읽는다. filename*=UTF-8''(퍼센트 인코딩)을 먼저 쓰고,
// 읽지 못하면 filename="..."을, 그것도 없으면 perfmanager.xlsx를 쓴다.
// 파일 이름에 경로 구분 글자가 있으면 _로 바꾼다.
export function fileNameFrom(header: string | null): string {
  if (!header) {
    return DEFAULT_FILE_NAME
  }
  let name: string | null = null
  const encoded = /filename\*=UTF-8''([^;]+)/i.exec(header)
  if (encoded) {
    try {
      name = decodeURIComponent(encoded[1].trim())
    } catch {
      name = null // 잘못된 퍼센트 인코딩은 무시하고 다음 방법을 쓴다
    }
  }
  if (!name) {
    const plain = /filename="([^"]+)"/i.exec(header)
    name = plain ? plain[1] : null
  }
  if (!name) {
    return DEFAULT_FILE_NAME
  }
  return name.replace(/[\\/:*?"<>|]/g, '_')
}

export type RunSummary = {
  id: number
  project_id: number
  name: string
  status: string
  series_first?: number | null // 차례로 잰 측정이면 그 차례의 첫 측정 번호(목록에서만 온다)
  started_at: string | null
  ended_at: string | null
  interval_sec: number
  duration_sec: number | null
  job_type?: string | null // 목록에서만 온다. 작업이 없으면 null
  has_devices: boolean // 장비 지표(windows나 linux 대상)가 있으면 true. 목록에서만 온다
  not_started_devices?: number // 시작하지 못한 장비 수(자체 사용량과 작업은 세지 않는다). 목록과 측정 정보에서 온다
}

export type RunTarget = {
  name: string
  device_id: number | null
  kind: 'windows' | 'windows_remote' | 'mac' | 'linux' | 'self' | 'llm' | 'load'
  status: 'running' | 'completed' | 'failed'
  error: string | null
  log_file: string | null
  missing_metrics: string[]
  clock_offset_sec: number | null
  start_result: 'not_connected' | 'start_failed' | null // 시작하지 못한 장비의 이유(연결 안 됨, 시작하지 못함)
}

// 측정 조회 응답의 작업 설정. API 키는 들어 있지 않다.
type JobInfo = {
  type: string
  series?: { id: number; order: number; first: number } // 차례로 잰 측정: 차례 번호, 순서, 첫 측정 번호
  // 작업 전후 유휴. 입력한 값과 실제 시각(기다리지 않은 쪽은 시각이 없다)
  idle?: {
    before_sec: number
    after_sec: number
    before?: { start: string; end?: string }
    after?: { start: string; end?: string }
  }
  model_ids?: number[]
  models?: { id: number; name: string; api: string; base_url: string; model: string; external: boolean }[]
  prompts?: string[]
  repeat?: number
  max_tokens?: number | null
  temperature?: number | null
  timeout_sec?: number
  allow_external?: boolean
  // 부하 측정(load). 변수 값은 없고 이름만 있다.
  tool?: string
  tool_path?: string
  script_path?: string
  target_name?: string
  variables?: string[]
  visible_variables?: string[]
  simple?: SimplePlan // 주소만 넣고 시작한 시험의 조건
}

// 부하 결과(job_result). 값은 서버가 계산한 것이고 화면은 고르기와 표시만 한다.
export type LoadSummary = {
  count: number
  failed: number
  failure_percent: number | null
  avg: number | null
  median: number | null
  p95: number | null
  p99: number | null
  max: number | null
  rps: number | null // 요청 수 ÷ rate_seconds. rate_seconds가 1초 미만이거나 없으면 null
  rate_seconds?: number | null // 초당 요청 수를 나눈 시간(초). 옛 결과에는 이 키가 없다
}

// 요청 이름과 묶음 이름은 같은 모양이다. codes는 실패한 요청의 응답 코드별 건수(많은 순, 10가지와 "그 밖"). 옛 결과와 묶음에는 없다.
export type LoadName = LoadSummary & { name: string; codes?: { code: string; count: number }[] }

export type LoadResult = {
  tool: string
  overall: LoadSummary
  names: LoadName[]
  groups?: LoadName[] // JMeter 묶음(Transaction Controller)별. 옛 결과에는 없다
  late_samples: number
  unpaired_requests: number
  threshold_failed: boolean
}

export type RunInfo = RunSummary & {
  stopping: boolean
  interrupted?: boolean // 멈춘 측정(비정상 종료로 중단됨)
  interrupted_until_sec?: number | null // 마지막 값까지의 초(멈춘 측정만)
  last_error: string | null
  targets: RunTarget[]
  job: JobInfo | null
  job_result?: LoadResult | null // 부하 측정이 끝나면 있다. 진행 중이거나 요청이 없으면 null
  idle_stage?: IdleStage // 지금 기다리는 유휴(진행 중일 때만). 없으면 null
}

// 작업 본문. 빈 선택 항목은 보내지 않는다(max_tokens, temperature, api_keys가 비었으면 빠진다).
export type LlmJobBody = {
  type: 'llm'
  model_ids: number[]
  prompts: string[]
  repeat: number
  timeout_sec: number
  allow_external: boolean
  max_tokens?: number
  temperature?: number
  api_keys?: Record<string, string>
}

// 시나리오 파일 대신 쓰는 간단한 조건(JMeter)
// method, body_kind, body: POST일 때만 보낸다. 기록에는 본문이 없으므로 저장된 조건에서는 body가 없다
export type SimplePlan = {
  url: string
  users: number
  duration_sec: number
  think_sec: number
  method?: 'GET' | 'POST'
  body_kind?: 'json' | 'form' | null
  body?: string
}

// 부하 작업 본문. 변수 값은 보내지만 서버는 이름만 저장한다. visible_variables는 가리지 않을 이름이다.
export type LoadJobBody = {
  type: 'load'
  tool: 'k6' | 'jmeter'
  tool_path: string
  script_path?: string // simple과 둘 중 하나만 보낸다
  simple?: SimplePlan
  target_name?: string
  variables: Record<string, string>
  visible_variables: string[]
}

// 시나리오 파일 찾아보기(GET /api/load/files): 폴더와 시나리오 파일 이름만. roots는 빈 폴더일 때의 시작 목록이다.
export type LoadFilesView = {
  folder: string
  parent: string | null
  roots: string[] | null
  folders: string[]
  files: string[]
  truncated: boolean
}

// 차례 결과 표의 값(GET /api/projects/{id}/series/{첫 측정 번호}). 값은 저장된 값을 읽은 것이다.
export type SeriesResults = {
  project_name: string
  first: number
  rows: {
    run_id: number
    name: string
    order: number
    users: number | null
    overall: LoadSummary | null
    devices: { name: string; cpu: number | null; mem: number | null }[]
    interrupted?: boolean
    interrupted_until_sec?: number | null
  }[]
}

// 차례로 재기 진행 상태(GET /api/series/active). state.reason은 멈추거나 실패한 까닭이다.
export type SeriesView = {
  id: number
  project_id: number
  users: number[]
  run_ids: number[] // 지금까지 시작한 측정 번호(순서대로)
  done: number
  current_run_id: number | null
  next_at: string | null
  state: { status: 'running' | 'rest' | 'done' | 'stopped' | 'failed'; reason: string | null }
}

export type RunCreate = {
  name: string
  device_ids: number[]
  interval_sec: number
  duration_sec?: number
  passwords?: Record<string, string>
  job?: LlmJobBody | LoadJobBody
  allow_missing_devices?: boolean // 작업이 있을 때 연결 안 된 장비가 있어도 진행한다. 사용자가 '서버 값 없이 진행'을 누른 경우만 true다
  idle_before_sec?: number // 작업 시작 전에 기다리는 초(0~600). 0이면 보내지 않는다
  idle_after_sec?: number // 작업이 끝난 뒤 측정을 닫기 전에 기다리는 초(0~600)
}

export type LlmApi = 'ollama' | 'openai'

export type LlmModel = {
  id: number
  project_id: number
  name: string
  api: LlmApi
  base_url: string
  model: string
  needs_key: boolean
  external: boolean
  created_at: string
}

type LlmModelCreate = {
  name: string
  api: LlmApi
  base_url: string
  model: string
  needs_key: boolean
}

export type LlmCheckResult = { ok: boolean; model_found: boolean | null }

export type LlmAnswer = {
  target: string
  prompt_index: number
  repeat_index: number
  status: 'completed' | 'failed' | 'cancelled'
  error: string | null
  text: string | null
  started_at: string
  metrics: Record<string, number> | null
}

type SamplePoint = { time: string; value: number }

type SampleList = { target: string; metric: string; samples: SamplePoint[] }

export type MetricSummary = { count: number; avg: number; max: number; p95: number }
export type RunStats = {
  run_id: number
  targets: {
    name: string
    metrics: Record<string, MetricSummary>
    gaps: { start: string; end: string; seconds: number }[]
    last_at?: string | null // 마지막 값의 시각. 값이 없으면 null
    short_until_sec?: number | null // 값이 측정 시간보다 일찍 끊겼으면 그 시점까지의 초(끊긴 장비)
  }[]
}

export type ToolItem = 'java' | 'jmeter' | 'k6'

export type LoadTools = {
  // path는 이 PC에서 찾은 경로(없으면 null), home은 내려받으면 놓일 폴더다
  items: Record<
    ToolItem,
    { name: string; version: string; size: number; source: string; license: string; path: string | null; home: string }
  >
  download: {
    state: 'idle' | 'running' | 'done' | 'failed' | 'cancelled'
    items: ToolItem[]
    item: ToolItem | null
    step: 'download' | 'extract' | null
    received: number
    error: string | null
  }
}

export const api = {
  version: () => request<{ version: string }>('GET', '/api/version'),
  health: () => request<{ status: string }>('GET', '/api/health'),
  activeRun: () => request<RunInfo | null>('GET', '/api/runs/active'),
  listRuns: (projectId: number) => request<RunSummary[]>('GET', `/api/projects/${projectId}/runs`),
  createRun: (projectId: number, body: RunCreate) => request<RunInfo>('POST', `/api/projects/${projectId}/runs`, body),
  startSeries: (projectId: number, body: RunCreate & { users: number[]; rest_sec: number }) =>
    request<{ id: number; run_ids: number[]; total: number }>('POST', `/api/projects/${projectId}/series`, body),
  activeSeries: () => request<SeriesView | null>('GET', '/api/series/active'),
  seriesResults: (projectId: number, first: number) => request<SeriesResults>('GET', `/api/projects/${projectId}/series/${first}`),
  stopSeries: (id: number) => request<SeriesView | null>('POST', `/api/series/${id}/stop`),
  getRun: (id: number, signal?: AbortSignal) => request<RunInfo>('GET', `/api/runs/${id}`, undefined, signal),
  getStats: (runId: number, signal?: AbortSignal) => request<RunStats>('GET', `/api/runs/${runId}/stats`, undefined, signal),
  // 엑셀 파일. 실패하면 서버 문장(또는 연결 안내)으로 ApiError를 던진다. 실패 본문은 파일로 저장되지 않는다.
  // split이 'device'이면 장비마다 엑셀 파일을 담은 zip을 받는다. 없으면 한 파일이다.
  exportRun: async (runId: number, signal?: AbortSignal, split?: 'device'): Promise<{ blob: Blob; filename: string }> => {
    const query = split ? `?split=${split}` : ''
    const response = await send('GET', `/api/runs/${runId}/export${query}`, undefined, signal)
    if (!response.ok) {
      throw errorFrom(response.status, await response.text())
    }
    let blob: Blob
    try {
      blob = await response.blob()
    } catch (caught) {
      if (signal?.aborted) {
        throw caught
      }
      reportConnection(false)
      throw new ApiError(0, CONNECTION_LOST, null)
    }
    return { blob, filename: fileNameFrom(response.headers.get('Content-Disposition')) }
  },
  stopRun: (id: number, force: boolean) => request<RunInfo>('POST', `/api/runs/${id}/stop`, { force }),
  getSamples: (runId: number, target: string, metric: string, after?: string, signal?: AbortSignal) => {
    const query = new URLSearchParams({ target, metric })
    if (after !== undefined) {
      query.set('after', after)
    }
    return request<SampleList>('GET', `/api/runs/${runId}/samples?${query.toString()}`, undefined, signal)
  },
  listProjects: () => request<Project[]>('GET', '/api/projects'),
  createProject: (body: { name: string }) =>
    request<Project>('POST', '/api/projects', body),
  deleteProject: (id: number) => request<null>('DELETE', `/api/projects/${id}`),
  getProject: (id: number) => request<Project>('GET', `/api/projects/${id}`),
  listDevices: (projectId: number, signal?: AbortSignal) =>
    request<Device[]>('GET', `/api/projects/${projectId}/devices`, undefined, signal),
  createDevice: (projectId: number, body: DeviceCreate) =>
    request<Device>('POST', `/api/projects/${projectId}/devices`, body),
  deleteDevice: (id: number) => request<null>('DELETE', `/api/devices/${id}`),
  updateDevice: (id: number, body: DevicePatch) => request<Device>('PATCH', `/api/devices/${id}`, body),
  renameRun: (id: number, name: string) => request<RunInfo>('PATCH', `/api/runs/${id}`, { name }),
  // 204면 null, 폴더를 못 지웠으면 { deleted, folder_kept: 이유 }
  deleteRun: (id: number) => request<{ deleted: boolean; folder_kept: string } | null>('DELETE', `/api/runs/${id}`),
  loadFiles: (tool: 'k6' | 'jmeter', folder: string) =>
    request<LoadFilesView>('GET', `/api/load/files?tool=${tool}&folder=${encodeURIComponent(folder)}`),
  sshKeys: () => request<{ paths: string[] }>('GET', '/api/ssh-keys'), // 이 PC의 개인 키 파일 경로만(내용은 없다)
  checkDevice: (id: number, body: CheckBody) => request<CheckResult>('POST', `/api/devices/${id}/check`, body),
  listLinks: (projectId: number, signal?: AbortSignal) =>
    request<DeviceLink[]>('GET', `/api/projects/${projectId}/links`, undefined, signal),
  createLink: (projectId: number, aId: number, bId: number) =>
    request<DeviceLink>('POST', `/api/projects/${projectId}/links`, { a_id: aId, b_id: bId }),
  deleteLink: (id: number) => request<null>('DELETE', `/api/links/${id}`),
  listLlmModels: (projectId: number, signal?: AbortSignal) =>
    request<LlmModel[]>('GET', `/api/projects/${projectId}/llm-models`, undefined, signal),
  createLlmModel: (projectId: number, body: LlmModelCreate) =>
    request<LlmModel>('POST', `/api/projects/${projectId}/llm-models`, body),
  deleteLlmModel: (id: number) => request<null>('DELETE', `/api/llm-models/${id}`),
  // 서버의 모델 이름 목록(모델 등록 칸의 모델 불러오기). 저장하지 않는다. 키는 이 요청의 본문에만 들어간다.
  // 예상 시간: 같은 모델이 이 프로젝트에서 답을 마친 요청의 지난 평균으로 계산한다. 지난 값이 없으면 seconds가 null이다.
  estimateLlm: (projectId: number, body: { model_ids: number[]; prompts: number; repeat: number }) =>
    request<{ seconds: number | null }>('POST', `/api/projects/${projectId}/llm-estimate`, body),
  fetchLlmModelNames: (body: { api: LlmApi; base_url: string; api_key?: string }) =>
    request<{ models: string[]; truncated: boolean }>('POST', '/api/llm-models/list-models', body),
  // 연결 확인. 키는 이 요청의 본문에만 들어간다. 키가 없으면 빈 본문을 보낸다.
  checkLlmModel: (id: number, apiKey?: string) =>
    request<LlmCheckResult>('POST', `/api/llm-models/${id}/check`, apiKey ? { api_key: apiKey } : {}),
  listAnswers: (runId: number, signal?: AbortSignal) =>
    request<LlmAnswer[]>('GET', `/api/runs/${runId}/answers`, undefined, signal),
  // 도구 확인: k6는 버전, JMeter는 폴더 파일과 java 버전. 실패하면 서버의 한국어 이유로 ApiError가 된다.
  checkLoadTool: (body: { tool: 'k6' | 'jmeter'; tool_path: string }, signal?: AbortSignal) =>
    request<{ tool: string; version: string }>('POST', '/api/load/check', body, signal),
  // 시나리오 파일이 시작할 때와 같은 규칙으로 맞는지만 본다. 파일 내용은 읽지 않는다.
  // 주소를 한 번 불러 상태 코드와 걸린 시간만 받는다. 누를 때만 부른다(응답 내용은 받지 않는다).
  probeAddress: (url: string) => request<{ status: number; elapsed_ms: number }>('POST', '/api/load/probe', { url }),
  checkLoadScript: (body: { tool: 'k6' | 'jmeter'; script_path: string }, signal?: AbortSignal) =>
    request<{ ok: boolean; variables: string[] }>('POST', '/api/load/check-script', body, signal),
  // 부하 도구가 이 PC에 있는지와 내려받기 진행 상태
  loadTools: (signal?: AbortSignal) => request<LoadTools>('GET', '/api/load/tools', undefined, signal),
  downloadTools: (items: ToolItem[]) => request<LoadTools>('POST', '/api/load/tools/download', { items }),
  cancelToolDownload: () => request<LoadTools>('POST', '/api/load/tools/cancel'),
}
