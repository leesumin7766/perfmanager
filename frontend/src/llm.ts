// LLM 화면의 계산과 규칙. 화면 코드에는 계산을 두지 않고 여기서 가져다 쓴다.
import type { LlmAnswer, LlmApi, LlmJobBody, LlmModel } from './api'
import { parseLocalTime } from './format'

export const MAX_MODELS = 10
export const MAX_PROMPTS = 20
export const MAX_PROMPT_CHARS = 20000
export const MAX_REPEAT = 20
export const MIN_TIMEOUT_SEC = 10
export const MAX_TIMEOUT_SEC = 1800

// 보낼 요청 수: 모델 × 질문 × 반복
export function requestCount(models: number, prompts: number, repeat: number): number {
  return models * prompts * repeat
}

// 연결 확인 결과를 사람이 읽는 문장으로 바꾼다. 실패 이유는 서버가 준 문장 그대로다.
export function checkMessage(result: { ok: boolean; model_found: boolean | null } | null, error: string | null): string {
  if (error !== null) {
    return `실패: ${error}`
  }
  if (result === null) {
    return ''
  }
  if (result.model_found === true) {
    return '연결됨. 모델을 찾았습니다.'
  }
  if (result.model_found === false) {
    return '연결됐지만 모델을 찾지 못함. 모델 이름을 확인하세요.'
  }
  return '연결됐지만 모델 목록을 확인하지 못함.'
}

export function apiLabel(api: LlmApi): string {
  return api === 'ollama' ? 'Ollama' : 'OpenAI 호환'
}

// 주소 칸의 예시. 종류를 바꾸면 이 예시가 바뀐다. 이미 입력한 주소는 지우지 않는다.
export function addressPlaceholder(api: LlmApi): string {
  return api === 'ollama' ? 'http://localhost:11434' : 'http://localhost:8080/v1'
}

type Direction = 'higher' | 'lower'

// 가장 좋은 값이 있는 자리들. 빈 값은 무시한다. 같은 값이면 모두 고른다.
// 값이 둘 미만이면 비교할 것이 없으므로 아무것도 고르지 않는다(모델이 하나면 표시하지 않는다).
export function bestIndexes(values: (number | null | undefined)[], direction: Direction): number[] {
  const present: [number, number][] = []
  values.forEach((value, index) => {
    if (typeof value === 'number' && !Number.isNaN(value)) {
      present.push([value, index])
    }
  })
  if (present.length < 2) {
    return []
  }
  const best = direction === 'higher' ? Math.max(...present.map(([v]) => v)) : Math.min(...present.map(([v]) => v))
  return present.filter(([value]) => value === best).map(([, index]) => index)
}

// 질문 번호와 반복 번호가 같은 답변들을 한 묶음으로 본다. 묶음 안의 순서는 서버가 준 순서(모델 순서)다.
type AnswerGroup = { promptIndex: number; repeatIndex: number; answers: LlmAnswer[] }

export function groupAnswers(answers: LlmAnswer[]): AnswerGroup[] {
  const groups = new Map<string, AnswerGroup>()
  for (const answer of answers) {
    const key = `${answer.prompt_index}:${answer.repeat_index}`
    let group = groups.get(key)
    if (!group) {
      group = { promptIndex: answer.prompt_index, repeatIndex: answer.repeat_index, answers: [] }
      groups.set(key, group)
    }
    group.answers.push(answer)
  }
  return [...groups.values()].sort((a, b) => a.promptIndex - b.promptIndex || a.repeatIndex - b.repeatIndex)
}

// 진행: 끝난 요청(완료, 실패, 중단)과 모델별 완료와 실패
type Progress = {
  finished: number
  completed: number
  failed: number
  byModel: Record<string, { completed: number; failed: number }>
}

export function progressOf(answers: LlmAnswer[], modelNames: string[]): Progress {
  const byModel: Record<string, { completed: number; failed: number }> = {}
  for (const name of modelNames) {
    byModel[name] = { completed: 0, failed: 0 }
  }
  let completed = 0
  let failed = 0
  for (const answer of answers) {
    const entry = byModel[answer.target] ?? { completed: 0, failed: 0 }
    byModel[answer.target] = entry
    if (answer.status === 'completed') {
      completed += 1
      entry.completed += 1
    } else if (answer.status === 'failed') {
      failed += 1
      entry.failed += 1
    }
  }
  return { finished: answers.length, completed, failed, byModel }
}

// 답변 하나의 상태 문장. 중단은 받은 데까지만 보여 준다는 뜻을 함께 적는다.
export function answerStatusText(answer: LlmAnswer): string {
  if (answer.status === 'completed') {
    return '완료'
  }
  if (answer.status === 'failed') {
    return '실패'
  }
  return '중단'
}

export function answerNote(answer: LlmAnswer): string | null {
  if (answer.status === 'failed') {
    return answer.error ?? '실패했습니다.'
  }
  if (answer.status === 'cancelled') {
    return '측정을 끝내 중단했습니다. 받은 데까지만 표시합니다.'
  }
  return null
}

// 그래프의 요청 구간: 완료한 답변만, 시작 시각부터 llm_total_sec만큼. 초 단위 epoch 값이다.
// 요청은 한 번에 하나만 보내므로 구간이 겹치면 안 된다. 시작 시각이 초 단위라 겹쳐 보일 때는
// 시작 순서로 놓고, 끝이 다음 구간의 시작을 넘으면 거기서 자른다. 시작이 같으면 짧은 구간을 그대로 두고
// 긴 구간을 짧은 것의 끝 뒤부터 그린다(짧은 구간이 사라지지 않게).
// 시작 시각은 초 단위이고 접속 시간을 포함하기 전이라 1~2초 어긋날 수 있다.
type RequestSpan = { target: string; start: number; end: number }

export function requestSpans(answers: LlmAnswer[]): RequestSpan[] {
  const raw: RequestSpan[] = []
  for (const answer of answers) {
    const total = answer.metrics?.llm_total_sec
    if (answer.status !== 'completed' || typeof total !== 'number') {
      continue
    }
    const moment = parseLocalTime(answer.started_at)
    if (!moment) {
      continue
    }
    const start = moment.getTime() / 1000
    raw.push({ target: answer.target, start, end: start + total })
  }
  raw.sort((a, b) => a.start - b.start || a.end - b.end)
  const out: RequestSpan[] = []
  for (const span of raw) {
    const last = out[out.length - 1]
    if (last === undefined || span.start >= last.end) {
      out.push(span)
    } else if (span.start > last.start) {
      last.end = span.start // 앞 구간을 다음 구간의 시작에서 자른다
      out.push(span)
    } else {
      span.start = last.end // 시작이 같으면 짧은 구간을 두고 긴 구간은 그 뒤부터 그린다
      if (span.end > span.start) {
        out.push(span)
      }
    }
  }
  return out.filter((span) => span.end > span.start)
}

// 비교 표의 한 줄. 값은 서버의 stats에서 그대로 가져오고, 여기서는 고르기와 개수 규칙만 한다.
export type StatsTarget = { name: string; metrics: Record<string, { count: number; avg: number; max: number; p95: number }> }

export type ComparisonRow = {
  name: string
  completed: number
  total: number
  firstAvg: number | null
  firstP95: number | null // 값이 하나뿐이면 null(표에서는 -)
  totalAvg: number | null
  totalP95: number | null
  tokensAvg: number | null
  outputAvg: number | null
  loadMax: number | null
}

const TIME_COLUMNS = ['firstAvg', 'firstP95', 'totalAvg', 'totalP95', 'loadMax'] as const

function summaryValue(stats: StatsTarget | undefined, metric: string, key: 'avg' | 'max' | 'p95'): number | null {
  const summary = stats?.metrics[metric]
  if (!summary) {
    return null
  }
  return summary[key]
}

function p95Value(stats: StatsTarget | undefined, metric: string): number | null {
  const summary = stats?.metrics[metric]
  if (!summary || summary.count < 2) {
    return null // 답변이 하나뿐이면 95백분위는 의미가 없어 -로 둔다
  }
  return summary.p95
}

export function comparisonRows(modelNames: string[], stats: StatsTarget[], answers: LlmAnswer[], total: number): ComparisonRow[] {
  return modelNames.map((name) => {
    const target = stats.find((item) => item.name === name)
    return {
      name,
      completed: answers.filter((answer) => answer.target === name && answer.status === 'completed').length,
      total,
      firstAvg: summaryValue(target, 'llm_first_token_sec', 'avg'),
      firstP95: p95Value(target, 'llm_first_token_sec'),
      totalAvg: summaryValue(target, 'llm_total_sec', 'avg'),
      totalP95: p95Value(target, 'llm_total_sec'),
      tokensAvg: summaryValue(target, 'llm_tokens_per_sec', 'avg'),
      outputAvg: summaryValue(target, 'llm_output_tokens', 'avg'),
      loadMax: summaryValue(target, 'llm_load_sec', 'max'),
    }
  })
}

// 각 열의 가장 좋은 자리. 출력 토큰은 많다고 좋은 것이 아니므로 고르지 않는다.
export function bestCells(rows: ComparisonRow[]): Record<keyof Omit<ComparisonRow, 'name' | 'completed' | 'total'>, boolean[]> {
  const result = {} as Record<string, boolean[]>
  const lowerBetter = new Set<string>(TIME_COLUMNS)
  for (const column of ['firstAvg', 'firstP95', 'totalAvg', 'totalP95', 'tokensAvg', 'outputAvg', 'loadMax'] as const) {
    const values = rows.map((row) => row[column])
    if (column === 'outputAvg') {
      result[column] = rows.map(() => false)
      continue
    }
    const direction: Direction = lowerBetter.has(column) ? 'lower' : 'higher'
    const best = bestIndexes(values, direction)
    result[column] = rows.map((_row, index) => best.includes(index))
  }
  return result as Record<keyof Omit<ComparisonRow, 'name' | 'completed' | 'total'>, boolean[]>
}

// 외부 서버 확인: 고른 모델 중 외부 주소가 있으면 확인이 필요하다
export function needsConsent(selected: LlmModel[]): boolean {
  return selected.some((model) => model.external)
}

// 입력 칸의 값은 모두 글자로 든다. 지우면 빈 글자가 되고, 검사할 때 숫자로 바꾼다.
export type JobForm = {
  modelIds: number[]
  prompts: string[]
  repeat: string
  maxTokens: string // 빈 문자열이면 보내지 않는다
  temperature: string // 빈 문자열이면 보내지 않는다
  timeoutSec: string
  allowExternal: boolean
  apiKeys: Record<number, string>
}

// 정수 칸: 숫자만, 범위 안이면 값, 아니면 null
export function intIn(text: string, min: number, max: number): number | null {
  if (!/^[0-9]+$/.test(text.trim())) {
    return null
  }
  const value = Number(text.trim())
  return value >= min && value <= max ? value : null
}

// 지금 화면에 있는 모델만 고른 것으로 본다. 목록에서 사라진 모델은 빠진다.
function activeModelIds(form: JobForm, models: LlmModel[]): number[] {
  return form.modelIds.filter((id) => models.some((model) => model.id === id))
}

// 고른 모델이 목록에서 사라졌으면 그 모델을 뺀다. 고른 것이 바뀌었으므로 외부 서버 확인도 푼다.
export function pruneForm(form: JobForm, models: LlmModel[]): JobForm {
  const kept = activeModelIds(form, models)
  if (kept.length === form.modelIds.length) {
    return form
  }
  return { ...form, modelIds: kept, allowExternal: false }
}

// 보낼 요청 수. 반복이 올바르지 않으면 null이다.
export function plannedRequests(form: JobForm, models: LlmModel[]): number | null {
  const repeat = intIn(form.repeat, 1, MAX_REPEAT)
  if (repeat === null) {
    return null
  }
  const prompts = form.prompts.filter((prompt) => prompt.trim() !== '').length
  return requestCount(activeModelIds(form, models).length, prompts, repeat)
}

const ASCII_KEY = /^[\x21-\x7e]+$/ // 공백 없는 인쇄 가능한 ASCII

// 시작 전에 고칠 것을 모두 돌려준다. 문장은 예전 것과 같다.
export function jobProblems(form: JobForm, models: LlmModel[]): string[] {
  const problems: string[] = []
  const ids = activeModelIds(form, models)
  const selected = models.filter((model) => ids.includes(model.id))
  if (selected.length === 0) {
    problems.push('모델을 하나 이상 고르세요.')
  }
  const prompts = form.prompts.map((prompt) => prompt.trim()).filter((prompt) => prompt !== '')
  if (prompts.length < 1 || prompts.length > MAX_PROMPTS) {
    problems.push(`질문은 1개부터 ${MAX_PROMPTS}개까지 입력하세요.`)
  }
  if (prompts.some((prompt) => prompt.length > MAX_PROMPT_CHARS)) {
    problems.push(`질문은 ${MAX_PROMPT_CHARS.toLocaleString('ko-KR')}자 이하로 입력하세요.`)
  }
  if (intIn(form.repeat, 1, MAX_REPEAT) === null) {
    problems.push(`반복 횟수는 1부터 ${MAX_REPEAT}까지 입력하세요.`)
  }
  if (form.maxTokens.trim() !== '' && intIn(form.maxTokens, 1, 32768) === null) {
    problems.push('최대 출력 토큰은 1부터 32,768까지 입력하세요.')
  }
  if (form.temperature.trim() !== '') {
    const value = Number(form.temperature)
    if (Number.isNaN(value) || value < 0 || value > 2) {
      problems.push('temperature는 0부터 2까지 입력하세요.')
    }
  }
  if (intIn(form.timeoutSec, MIN_TIMEOUT_SEC, MAX_TIMEOUT_SEC) === null) {
    problems.push(`답변 제한 시간은 ${MIN_TIMEOUT_SEC}초부터 ${MAX_TIMEOUT_SEC}초까지 입력하세요.`)
  }
  if (needsConsent(selected) && !form.allowExternal) {
    problems.push('외부 서버로 질문을 보내도 된다는 확인이 필요합니다.')
  }
  for (const model of selected) {
    if (!model.needs_key) {
      continue
    }
    const key = (form.apiKeys[model.id] ?? '').trim()
    if (key === '') {
      problems.push(`모델 '${model.name}'의 API 키를 입력하세요.`)
    } else if (!ASCII_KEY.test(key)) {
      problems.push(`모델 '${model.name}'의 API 키는 공백 없는 영문과 숫자 등으로 입력하세요.`)
    }
  }
  return problems
}

export function validateJobForm(form: JobForm, models: LlmModel[]): string | null {
  return jobProblems(form, models)[0] ?? null
}

// 요청 본문. 빈 선택 항목은 빠진다: 최대 출력 토큰과 temperature가 비었으면 없고, 키가 없으면 api_keys도 없다.
// 검사를 통과한 뒤에만 부른다. 지금 있는 모델만 넣는다.
export function buildJobBody(form: JobForm, models: LlmModel[]): LlmJobBody {
  const ids = activeModelIds(form, models)
  const body: LlmJobBody = {
    type: 'llm',
    model_ids: [...ids],
    prompts: form.prompts.map((prompt) => prompt.trim()).filter((prompt) => prompt !== ''),
    repeat: intIn(form.repeat, 1, MAX_REPEAT) ?? 1,
    timeout_sec: intIn(form.timeoutSec, MIN_TIMEOUT_SEC, MAX_TIMEOUT_SEC) ?? MIN_TIMEOUT_SEC,
    allow_external: form.allowExternal,
  }
  if (form.maxTokens.trim() !== '') {
    body.max_tokens = Number(form.maxTokens)
  }
  if (form.temperature.trim() !== '') {
    body.temperature = Number(form.temperature)
  }
  const keys: Record<string, string> = {}
  for (const model of models) {
    if (model.needs_key && ids.includes(model.id)) {
      const key = (form.apiKeys[model.id] ?? '').trim()
      if (key !== '') {
        keys[String(model.id)] = key
      }
    }
  }
  if (Object.keys(keys).length > 0) {
    body.api_keys = keys
  }
  return body
}

// 고른 모델이나 질문이 바뀌면 외부 서버 확인을 푼다(다시 확인하게 한다).
export function changeModels(form: JobForm, modelIds: number[]): JobForm {
  const same = modelIds.length === form.modelIds.length && modelIds.every((id, index) => id === form.modelIds[index])
  return same ? form : { ...form, modelIds, allowExternal: false }
}

// 질문이 모두 비었을 때 넣는 예시 3개: 짧은 답, 긴 답, 요약. 누를 때만 넣는다.
export const EXAMPLE_PROMPTS = [
  '서울의 인구는 대략 몇 명인가요? 한 문장으로 답해 주세요.',
  '인공지능이 사회에 미치는 영향을 장점과 단점으로 나누어 자세히 설명해 주세요.',
  '아래 글을 세 문장으로 요약해 주세요.\n\n퍼시픽 연안의 작은 마을 로이에는 백 년 된 등대가 하나 있습니다. 이 등대는 지금도 밤마다 불빛을 냅니다. 주말이면 마을 사람들은 등대 앞 바위에 모여 낚시를 하거나 바다를 바라봅니다. 최근에는 관광객이 늘어 작은 카페와 기념품 가게도 생겼습니다. 마을 의회는 등대를 지키면서도 주변 개발은 천천히 하기로 했습니다.',
]

// 예상 시간을 묻는 입력. 고른 모델이 없거나 질문이 비었으면 null이다.
export function estimateBody(form: JobForm, models: LlmModel[]): { model_ids: number[]; prompts: number; repeat: number } | null {
  const modelIds = activeModelIds(form, models)
  const prompts = form.prompts.filter((prompt) => prompt.trim() !== '').length
  const repeat = intIn(form.repeat, 1, MAX_REPEAT)
  if (modelIds.length === 0 || prompts === 0 || repeat === null) {
    return null
  }
  return { model_ids: modelIds, prompts, repeat }
}

// 예상 시간의 글자. 1분 미만은 초, 그 이상은 분으로 보인다(짧게).
export function estimateText(seconds: number): string {
  if (Math.round(seconds) < 60) {
    return `약 ${Math.max(1, Math.round(seconds))}초`
  }
  return `약 ${Math.max(1, Math.round(seconds / 60))}분`
}

export function changePrompts(form: JobForm, prompts: string[]): JobForm {
  return { ...form, prompts, allowExternal: false }
}

// 막대 색에 투명도를 준다(#RRGGBB → rgba). 그래프 배경의 요청 구간에 쓴다.
export function withAlpha(hex: string, alpha: number): string {
  const value = hex.replace('#', '')
  const red = parseInt(value.slice(0, 2), 16)
  const green = parseInt(value.slice(2, 4), 16)
  const blue = parseInt(value.slice(4, 6), 16)
  return `rgba(${red}, ${green}, ${blue}, ${alpha})`
}

// 답변이 없는 칸에 적을 문장. 연속 실패로 중단한 모델이면 그렇게, 측정이 먼저 끝났으면 그렇게 적는다.
// 사실이 아닌 이유를 적지 않도록 판단은 여기서만 한다.
export type TargetState = { status: string; error: string | null }

const HALT_MARK = '연속 3번 실패'

export function missingAnswerText(running: boolean, target: { status: string; error: string | null } | undefined): string {
  if (target && target.status === 'failed' && target.error !== null && target.error.includes(HALT_MARK)) {
    return '보내지 않았습니다(연속 실패로 중단한 모델).'
  }
  if (running) {
    return '아직 받지 않았습니다.'
  }
  return '측정이 먼저 끝나 보내지 않았습니다.'
}

// 모델 이름을 따라 정하는 이름. 같은 이름이 있으면 뒤에 번호를 붙인다(장비 이름과 같은 방식).
export function modelNameFor(model: string, existing: string[]): string {
  const base = model.trim()
  if (base === '') {
    return ''
  }
  const taken = new Set(existing.map((name) => name.trim().toLowerCase()))
  if (!taken.has(base.toLowerCase())) {
    return base
  }
  let number = 2
  while (taken.has(`${base} ${number}`.toLowerCase())) {
    number += 1
  }
  return `${base} ${number}`
}
