// 준비된 측정(18단계)의 화면 판단과 AI에게 줄 문장. 값을 만들거나 저장하지 않는다.
// 비밀 값(비밀번호, API 키, 가리는 변수 값)은 이 파일이 다루지 않는다. 시작할 때 화면에서 직접 받는다.

import type { Device, LlmJobBody, LlmModel, LoadJobBody, RunCreate, StoredPlan } from '../api'
import { buildJobBody, validateJobForm, type JobForm } from '../llm'
import { buildLoadBody, validateLoadForm, type LoadForm } from '../load'
import { buildRunBody, type RunBuild } from '../runRequest'

export const NEED_NAME: Record<StoredPlan['needs'][number]['kind'], string> = {
  password: '비밀번호',
  api_key: 'API 키',
  external: '외부 LLM 허용',
  secret_variable: '비밀 변수 값',
  load_confirm: '부하 대상 확인',
}

// 카드에 적을 필요한 것. 비어 있으면 []다.
export function needLines(plan: StoredPlan): string[] {
  return plan.needs.map((need) => {
    const names = need.names.filter((name) => name !== '')
    return names.length > 0 ? `${NEED_NAME[need.kind]}: ${names.join(', ')}` : NEED_NAME[need.kind]
  })
}

// 필요한 것이 하나도 없으면 "이대로 시작", 있으면 "확인하고 시작"이다.
export function startKind(plan: StoredPlan): 'start' | 'confirm' {
  return plan.needs.length === 0 ? 'start' : 'confirm'
}

// "이대로 시작"의 본문. 필요한 것이 있으면 null이다(그때는 양식을 연다).
export function startBody(plan: StoredPlan): RunCreate | null {
  if (startKind(plan) !== 'start' || plan.job?.type === 'load') {
    return null
  }
  let job: LlmJobBody | undefined
  if (plan.job?.type === 'llm') {
    job = {
      type: 'llm',
      model_ids: plan.job.models.map((model) => model.id),
      prompts: plan.job.prompts,
      repeat: plan.job.repeat,
      timeout_sec: plan.job.timeout_sec,
      allow_external: false,
      ...(plan.job.max_tokens !== null ? { max_tokens: plan.job.max_tokens } : {}),
      ...(plan.job.temperature !== null ? { temperature: plan.job.temperature } : {}),
    }
  }
  return {
    name: plan.name,
    device_ids: plan.devices.map((device) => device.id),
    interval_sec: plan.interval_sec,
    ...(plan.duration_sec !== null ? { duration_sec: plan.duration_sec } : {}),
    ...(job ? { job } : {}),
  }
}

export type PlanForms = {
  name: string
  interval: string
  timed: boolean
  minutes: string
  seconds: string
  chosenIds: number[]
  jobKind: 'none' | 'llm' | 'load'
  job: JobForm
  load: LoadForm
}

// 저장된 준비된 측정을 측정 양식의 값으로 바꾼다. 비밀 값은 비워 둔다. 확인란은 다시 누르게 푼다.
export function formsFromPlan(plan: StoredPlan, load: LoadForm): PlanForms {
  const duration = plan.duration_sec
  const job: JobForm = {
    modelIds: [],
    prompts: [''],
    repeat: '1',
    maxTokens: '',
    temperature: '',
    timeoutSec: '300',
    allowExternal: false,
    apiKeys: {},
  }
  let jobKind: PlanForms['jobKind'] = 'none'
  let nextLoad = load
  if (plan.job?.type === 'llm') {
    jobKind = 'llm'
    job.modelIds = plan.job.models.map((model) => model.id)
    job.prompts = plan.job.prompts.length > 0 ? plan.job.prompts : ['']
    job.repeat = String(plan.job.repeat)
    job.maxTokens = plan.job.max_tokens === null ? '' : String(plan.job.max_tokens)
    job.temperature = plan.job.temperature === null ? '' : String(plan.job.temperature)
    job.timeoutSec = String(plan.job.timeout_sec)
  } else if (plan.job?.type === 'load') {
    jobKind = 'load'
    const visible = new Set(plan.job.visible_variables)
    nextLoad = {
      ...load,
      tool: plan.job.tool,
      paths: { ...load.paths, [plan.job.tool]: { toolPath: plan.job.tool_path, scriptPath: plan.job.script_path } },
      targetName: plan.job.target_name ?? '',
      confirmed: false,
      variables: Object.entries(plan.job.variables).map(([name, value], index) => ({
        id: load.nextId + index,
        name,
        value: visible.has(name) && value !== null ? value : '',
        hide: !visible.has(name),
      })),
      nextId: load.nextId + Object.keys(plan.job.variables).length,
    }
  }
  return {
    name: plan.name,
    interval: String(plan.interval_sec),
    timed: duration !== null,
    minutes: duration === null ? '10' : String(Math.floor(duration / 60)),
    seconds: duration === null ? '0' : String(duration % 60),
    chosenIds: plan.devices.map((device) => device.id),
    jobKind,
    job,
    load: nextLoad,
  }
}

// AI에게 붙여 넣을 문장. 주소는 지금 보고 있는 주소의 기준이다.
export function promptText(origin: string, mode: 'setup' | 'all', goal = '[여기에 측정하고 싶은 것을 적으세요]'): string {
  const url = `${origin}/#/ai`
  const modeText =
    mode === 'setup'
      ? '설정만 맡기기: 바꿀 것을 보여 주고 적용한 뒤, 맵 주소를 알려 주고 멈춰 주세요. 제가 맵에서 직접 시작합니다.'
      : '모두 맡기기: 묻지 않고 준비하고 적용해서 시작하고, 결과까지 정리해 주세요. 부하 테스트 시작, 외부 LLM으로 질문 보내기, 삭제, 처음 보는 서버 지문 수락은 시작 전에 저에게 확인받으세요.'
  return [
    `perfmanager에서 성능 측정을 설정해 주세요. 주소: ${url}`,
    `방식: ${modeText}`,
    `측정하고 싶은 것: ${goal}`,
    '이 주소는 제 PC에서 도는 브라우저로만 열 수 있습니다. 클라우드의 원격 브라우저에서는 접속할 수 없습니다.',
    '비밀번호, API 키, 비밀 변수의 값은 저에게 묻지 말고, 필요하면 제가 화면에 직접 넣겠습니다.',
    '주소, 계정, 경로를 지어내지 마세요. 모르면 저에게 물어보세요.',
  ].join('\n')
}

// 양식의 값을 측정 시작 요청으로 만든다. RunStartForm의 제출과 같은 순서다(시험이 이 함수로 되돌아오는 값을 본다).
export function requestFromForms(forms: PlanForms, devices: Device[], models: LlmModel[]): RunBuild {
  let job: LlmJobBody | LoadJobBody | undefined
  if (forms.jobKind === 'llm') {
    const jobError = validateJobForm(forms.job, models)
    if (jobError !== null) {
      return { ok: false, error: jobError }
    }
    job = buildJobBody(forms.job, models)
  } else if (forms.jobKind === 'load') {
    const loadError = validateLoadForm(forms.load)
    if (loadError !== null) {
      return { ok: false, error: loadError }
    }
    job = buildLoadBody(forms.load)
  }
  const chosen = devices.filter((device) => forms.chosenIds.includes(device.id))
  return buildRunBody(
    { name: forms.name, intervalText: forms.interval, timed: forms.timed, minutes: forms.minutes, seconds: forms.seconds },
    chosen,
    {},
    job,
  )
}

// 시작에 성공하면 준비된 측정을 지운다. 그 사이에 새로 저장된 다른 측정(created_at이 다름)은 지우지 않는다.
export type PlanClient = {
  getPlan: (projectId: number) => Promise<{ created_at: string } | null>
  deletePlan: (projectId: number) => Promise<unknown>
}

export async function deletePlanIfSame(client: PlanClient, projectId: number, createdAt: string): Promise<void> {
  const current = await client.getPlan(projectId).catch(() => null)
  if (current !== null && current.created_at === createdAt) {
    await client.deletePlan(projectId).catch(() => undefined)
  }
}

// 시간 칸의 글: 20초, 10분, 1분 30초, 직접 종료
export function durationLabel(seconds: number | null): string {
  if (seconds === null) {
    return '직접 종료'
  }
  const minutes = Math.floor(seconds / 60)
  const rest = seconds % 60
  if (minutes === 0) {
    return `${rest}초`
  }
  return rest === 0 ? `${minutes}분` : `${minutes}분 ${rest}초`
}

// 남은 장비도 작업도 없으면(모두 지워졌으면) 시작할 수 없다. 이유를 글로 보인다.
export function nothingToRun(plan: StoredPlan): string | null {
  if (plan.devices.length === 0 && plan.job === null) {
    return '측정할 장비와 작업이 없습니다. 지워진 장비를 맵에서 다시 넣거나, 지우기를 누르세요.'
  }
  return null
}
