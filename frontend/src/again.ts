// 다시 측정(30단계 사이클 11): 끝난 측정의 조건으로 새 측정 칸을 채우는 순수 함수.
// 서버에 없는 값(비밀번호, API 키, 변수 값)은 만들지 않는다. 외부 서버 확인과 대상 확인란은 꺼 둔다.
import type { Device, LlmModel, RunInfo } from './api'
import { needsSetup } from './map'
import { addVariable, EMPTY_LOAD_FORM, updateVariable, type LoadForm } from './load'
import type { JobForm } from './llm'
import { CUSTOM_TIME, TIME_PRESETS } from './startForm'

export type AgainKind = 'none' | 'load' | 'llm'

export type AgainLoad = {
  tool: LoadForm['tool']
  toolPath: string
  scriptPath: string
  useFile: boolean // 시나리오 파일로 시작했는지. 아니면 주소로 시작했다
  simple: { url: string; users: string; seconds: string; think: string }
  targetName: string
  variables: { name: string; hide: boolean }[] // 이름과 가리기만 있다. 값은 없다
}

export type AgainLlm = {
  modelIds: number[]
  prompts: string[]
  repeat: string
  maxTokens: string // 빈 문자열이면 비었던 것
  temperature: string
  timeoutSec: string
}

export type AgainPlan = {
  kind: AgainKind
  deviceIds: number[] // 지금 장비 목록에 있는 장비만
  dropped: string[] // 지워져서 뺀 장비와 모델의 이름
  intervalText: string
  timed: boolean
  minutes: string | null // 측정 시간을 지정했을 때만 있다
  seconds: string | null
  load: AgainLoad | null
  llm: AgainLlm | null
}

// 측정 정보(RunInfo)에서 새 측정 칸의 채울 값을 만든다. 장비와 모델은 지금 있는 것만 고른다.
export function againPlanOf(run: RunInfo, devices: Device[], models: LlmModel[]): AgainPlan {
  const dropped: string[] = []
  const deviceIds: number[] = []
  for (const target of run.targets) {
    if (target.kind === 'self' || target.kind === 'llm' || target.kind === 'load' || target.device_id === null) {
      continue
    }
    const device = devices.find((item) => item.id === target.device_id)
    // 지워졌거나 접속 정보가 없는 장비는 고르지 않는다. 뺀 이름은 알림에 보인다(시작을 막지 않도록)
    if (device === undefined || needsSetup(device)) {
      dropped.push(target.name)
    } else {
      deviceIds.push(target.device_id)
    }
  }
  const duration = run.duration_sec
  const base = {
    deviceIds,
    dropped,
    intervalText: String(run.interval_sec),
    timed: duration !== null,
    minutes: duration === null ? null : String(Math.floor(duration / 60)),
    seconds: duration === null ? null : String(duration % 60),
    load: null,
    llm: null,
  }
  const job = run.job
  if (job === null) {
    return { ...base, kind: 'none' }
  }
  if (job.type === 'load') {
    const visible = job.visible_variables ?? []
    const simple = job.simple
    const load: AgainLoad = {
      tool: job.tool === 'jmeter' ? 'jmeter' : 'k6',
      toolPath: job.tool_path ?? '',
      scriptPath: job.script_path ?? '',
      useFile: job.script_path !== undefined && job.script_path !== null,
      simple: simple
        ? { url: simple.url, users: String(simple.users), seconds: String(simple.duration_sec), think: String(simple.think_sec) }
        : { ...EMPTY_LOAD_FORM.simple },
      targetName: job.target_name ?? '',
      variables: (job.variables ?? []).map((name) => ({ name, hide: !visible.includes(name) })),
    }
    return { ...base, kind: 'load', load }
  }
  if (job.type === 'llm') {
    const available = new Set(models.map((model) => model.id))
    const modelIds = (job.model_ids ?? []).filter((id) => available.has(id))
    for (const model of job.models ?? []) {
      if (!available.has(model.id) && !dropped.includes(model.name)) {
        dropped.push(model.name)
      }
    }
    const llm: AgainLlm = {
      modelIds,
      prompts: job.prompts && job.prompts.length > 0 ? job.prompts : [''],
      repeat: String(job.repeat ?? 1),
      maxTokens: job.max_tokens === undefined || job.max_tokens === null ? '' : String(job.max_tokens),
      temperature: job.temperature === undefined || job.temperature === null ? '' : String(job.temperature),
      timeoutSec: String(job.timeout_sec ?? 300),
    }
    return { ...base, kind: 'llm', llm }
  }
  return { ...base, kind: 'none' }
}

// 부하 칸의 양식: 도구, 경로, 방식, 주소, 대상 이름, 변수(이름과 가리기). 확인란은 다시 체크해야 한다.
export function loadFormOf(base: LoadForm, load: AgainLoad): LoadForm {
  let next: LoadForm = {
    ...base,
    tool: load.tool,
    paths: { ...base.paths, [load.tool]: { toolPath: load.toolPath, scriptPath: load.scriptPath } },
    useFile: { ...base.useFile, [load.tool]: load.useFile },
    simple: load.simple,
    targetName: load.targetName,
    variables: [],
    confirmed: false,
  }
  for (const variable of load.variables) {
    next = addVariable(next)
    next = updateVariable(next, next.nextId - 1, { name: variable.name, hide: variable.hide })
  }
  return next
}

// LLM 칸의 양식. API 키와 외부 서버 확인은 비운다.
export function jobFormOf(base: JobForm, llm: AgainLlm): JobForm {
  return {
    ...base,
    modelIds: llm.modelIds,
    prompts: llm.prompts,
    repeat: llm.repeat,
    maxTokens: llm.maxTokens,
    temperature: llm.temperature,
    timeoutSec: llm.timeoutSec,
    allowExternal: false,
    apiKeys: {},
  }
}

// 시간 칸의 빠른 고르기: 분과 초가 선택지와 맞으면 그 값, 아니면 직접 입력이다.
export function timeChoiceFor(minutes: string | null, seconds: string | null): string {
  if (minutes === null || seconds === null) {
    return CUSTOM_TIME
  }
  const total = Number(minutes) * 60 + Number(seconds)
  const preset = TIME_PRESETS.find((item) => item.minutes * 60 === total)
  return preset !== undefined && Number(seconds) === 0 ? preset.value : CUSTOM_TIME
}
