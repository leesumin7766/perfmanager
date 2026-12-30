// 부하 측정(k6·JMeter) 화면의 계산. 화면 코드는 여기 있는 함수를 부르고, 계산은 하지 않는다.
// 서버의 검사와 같은 규칙을 먼저 보여 주되, 최종 판단은 서버가 한다.
import type uPlot from 'uplot'
import { isSeries, parseUsers, restOf } from './seriesRun'
import type { LoadJobBody, LoadName, LoadResult, LoadSummary, LoadTools, RunStats, SimplePlan, ToolItem } from './api'

type LoadTool = 'k6' | 'jmeter'

// auto: 시나리오에서 찾았거나 저장된 조건에서 불러온 줄이다. 값이 비어 있으면 '대기' 상태라 보내지 않는다.
type LoadVariable = { id: number; name: string; value: string; hide: boolean; auto?: boolean }

// 대기 줄: 자동으로 넣었고 아직 값을 적지 않았다. 시나리오의 기본값을 쓴다.
export function isPending(variable: LoadVariable): boolean {
  return variable.auto === true && variable.value === ''
}

// 도구마다 따로 기억하는 경로. k6.exe 파일과 JMeter 폴더는 다른 것이고, 시나리오도 도구마다 다르다.
type LoadPaths = { toolPath: string; scriptPath: string }

// 도구 확인 결과. 도구나 경로가 바뀌면 이 결과는 더 이상 맞지 않는다.
export type LoadCheck = { tool: LoadTool; toolPath: string; version: string }

// 주소만 넣고 하는 시험(JMeter)의 입력. 칸에 적은 그대로의 글자다.
// method, bodyKind, body: 주소 방식의 GET/POST와 본문. 본문은 저장하지 않는다(기록, 최근 조건, 저장 칸에 남기지 않는다)
type SimpleForm = {
  url: string
  users: string
  seconds: string
  think: string
  rest: string
  method: 'GET' | 'POST'
  bodyKind: 'json' | 'form'
  body: string
  bodyLost?: boolean // 다시 측정이나 최근 조건으로 불러와 본문이 빠졌다. 그때만 '다시 적으세요'를 보인다
}

const BODY_LIMIT_BYTES = 32 * 1024

export type LoadForm = {
  tool: LoadTool
  paths: Record<LoadTool, LoadPaths>
  useFile: Record<LoadTool, boolean> // 도구마다 따로 기억한다. 참이면 시나리오 파일을, 거짓이면 주소만 쓴다
  simple: SimpleForm
  targetName: string
  variables: LoadVariable[]
  confirmed: boolean // 부하를 줘도 되는 대상인지 확인했다. 도구나 시나리오가 바뀌면 풀린다.
  nextId: number
}

export type Range = [number, number]

export const LOAD_PREFS_KEY = 'perfmanager.load.prefs'
const MAX_LOAD_VARIABLES = 50
const MAX_LOAD_VALUE_CHARS = 1000
const NAME_PAGE = 50 // 요청 이름은 이만큼만 먼저 보이고, 나머지는 "모두 보기"로 연다
const VARIABLE_NAME = /^[A-Za-z_][A-Za-z0-9_.]*$/
const NAME_MESSAGE = '변수 이름은 영문이나 밑줄로 시작하고 영문, 숫자, 밑줄, 점만 쓸 수 있습니다.'

const EMPTY_PATHS: LoadPaths = { toolPath: '', scriptPath: '' }

export const EMPTY_LOAD_FORM: LoadForm = {
  tool: 'k6',
  paths: { k6: EMPTY_PATHS, jmeter: EMPTY_PATHS },
  useFile: { k6: false, jmeter: false },
  simple: { url: '', users: '10', seconds: '60', think: '1', rest: '10', method: 'GET', bodyKind: 'json', body: '' },
  targetName: '',
  variables: [],
  confirmed: false,
  nextId: 1,
}

// 탐색기의 "경로로 복사"는 큰따옴표를 붙인다. 앞뒤의 공백과 큰따옴표를 뗀다.
// 처음 쓰는 사람이 고를 도구. 이 PC에 JMeter만 있으면 JMeter, 둘 다 있거나 없으면 k6다.
export function readyToolOf(tools: LoadTools): LoadTool {
  return tools.items.jmeter.path !== null && tools.items.k6.path === null ? 'jmeter' : 'k6'
}

// 도구 준비 판정 하나. 칸과 선택지가 함께 쓴다. 적은 경로가 서버에서 확인됐거나(verified), 이 PC에서 찾은 경로와 같으면 준비됨이다.
export function toolReady(entered: string, found: string | null, verified: string | null): boolean {
  const path = trimPath(entered)
  if (path === '') {
    return false
  }
  return path === (verified === null ? null : trimPath(verified)) || path === (found === null ? null : trimPath(found))
}

export function trimPath(text: string): string {
  let value = text.trim()
  for (let round = 0; round < 4 && value.length >= 2 && value.startsWith('"') && value.endsWith('"'); round += 1) {
    value = value.slice(1, -1).trim()
  }
  return value
}

export function currentPaths(form: LoadForm): LoadPaths {
  return form.paths[form.tool]
}

// 주소만 넣는 방식인지. 도구마다 따로 기억한 방식을 쓴다.
export function isSimple(form: LoadForm): boolean {
  return !form.useFile[form.tool]
}

// 주소만 넣는 시험의 칸마다 고칠 것. 주소가 비었으면 형식은 보지 않는다.
function simpleProblems(simple: SimpleForm, tool: LoadTool): string[] {
  const problems: string[] = []
  const url = simple.url.trim()
  if (url === '') {
    problems.push('시험할 주소를 입력하세요.')
  } else if (!/^https?:\/\/[^\s/]/i.test(url) || /\s/.test(url)) {
    problems.push('주소는 http:// 또는 https://로 시작해야 하고 공백이 없어야 합니다.')
  }
  const whole = (text: string, max: number) => /^\d+$/.test(text.trim()) && Number(text) >= 1 && Number(text) <= max
  // 접속자 수는 한 명이거나 쉼표로 나눈 여러 명(차례로 재기, 2~10개)이다
  const users = parseUsers(simple.users)
  if (!users.ok) {
    problems.push(users.message)
  } else if (isSeries(users.users) && restOf(simple.rest) === null) {
    problems.push('측정 사이 쉬는 시간은 0초부터 600초까지 입력하세요.')
  }
  if (!whole(simple.seconds, 86400)) {
    problems.push('시험 시간은 1초부터 86400초까지의 정수로 입력하세요.')
  }
  const think = Number(simple.think)
  if (simple.think.trim() === '' || !(think >= 0 && think <= 60)) {
    problems.push('요청 사이 쉬는 시간은 0초부터 60초까지 입력하세요.')
  }
  if (simple.method === 'POST') {
    problems.push(...bodyProblems(simple, tool))
  }
  return problems
}

// POST 본문 검사. 다시 측정으로 불러온 칸은 본문이 비어 있으므로 다시 적으라고 알린다(빈 본문으로 조용히 재지 않는다).
// 값은 문장에 넣지 않는다.
function bodyProblems(simple: SimpleForm, tool: LoadTool): string[] {
  if (simple.body.trim() === '') {
    return [simple.bodyLost === true ? 'POST 본문을 다시 적으세요. 저장하지 않은 본문은 불러올 수 없습니다.' : '본문을 적으세요.']
  }
  if (new TextEncoder().encode(simple.body).length > BODY_LIMIT_BYTES) {
    return ['본문은 32KB까지 입력할 수 있습니다.']
  }
  if (simple.bodyKind === 'json') {
    try {
      JSON.parse(simple.body)
    } catch {
      return ['JSON 본문이 올바르지 않습니다.']
    }
  }
  if (tool === 'jmeter' && simple.body.includes('${')) {
    return ['JMeter 본문에는 ${ 를 넣을 수 없습니다.']
  }
  return []
}

// 차례로 재기의 접속자 수 칸은 여러 값이다. 측정 본문에는 첫 값을 넣는다(서버가 값마다 다시 넣는다).
function firstUsers(text: string): number {
  const parsed = parseUsers(text)
  return parsed.ok ? parsed.users[0] : Number(text)
}

function simpleBody(simple: SimpleForm): SimplePlan {
  const plan: SimplePlan = {
    url: simple.url.trim(),
    users: firstUsers(simple.users),
    duration_sec: Number(simple.seconds),
    think_sec: Number(simple.think),
    method: simple.method,
  }
  if (simple.method === 'POST') {
    plan.body_kind = simple.bodyKind
    plan.body = simple.body
  }
  return plan
}

// 측정 결과에 보일 시험 조건
export function simpleText(plan: SimplePlan): string {
  return `${requestText(plan)} · 동시 접속자 ${plan.users}명 · ${plan.duration_sec}초 · 요청 사이 ${plan.think_sec}초 쉼`
}

// 요청 방식이 POST면 방식과 본문 종류를 붙인다(본문 내용은 없다). GET은 주소 그대로다.
export function requestText(plan: { url: string; method?: 'GET' | 'POST'; body_kind?: 'json' | 'form' | null }): string {
  if (plan.method !== 'POST') {
    return plan.url
  }
  const kind = plan.body_kind === 'json' ? 'JSON' : plan.body_kind === 'form' ? '폼' : null
  return kind !== null ? `POST ${plan.url} · ${kind} 본문` : `POST ${plan.url} · 본문`
}

// 이름과 값이 모두 빈 행은 없는 것으로 본다.
function isBlankRow(variable: LoadVariable): boolean {
  return variable.name.trim() === '' && variable.value === ''
}

// 검사 문장. 없으면 null. 값은 문장에 넣지 않는다.
export function variableProblem(variables: LoadVariable[]): string | null {
  const rows = variables.filter((variable) => !isBlankRow(variable) && !isPending(variable))
  if (rows.length > MAX_LOAD_VARIABLES) {
    return `변수는 ${MAX_LOAD_VARIABLES}개까지 넣을 수 있습니다.`
  }
  const seen = new Set<string>()
  for (const row of rows) {
    const name = row.name.trim()
    if (name === '') {
      return '변수 이름을 입력하세요. 값만 있는 행은 이름이 있어야 보낼 수 있습니다.'
    }
    if (!VARIABLE_NAME.test(name)) {
      return NAME_MESSAGE
    }
    if (seen.has(name)) {
      return `같은 변수 이름이 두 번 있습니다: ${name}`
    }
    seen.add(name)
    // 가리는 변수의 값이 비어 있으면 시작하지 않는다. 비워 둘 변수라면 가리기를 끄라고 알린다. 값은 문장에 넣지 않는다.
    if (row.hide && row.value.trim() === '') {
      return `변수 '${name}'의 값이 비어 있습니다. 비워 두려면 '결과에서 가리기'를 끄세요.`
    }
    if (row.value.length > MAX_LOAD_VALUE_CHARS) {
      return `변수 값은 ${MAX_LOAD_VALUE_CHARS}자까지 입력할 수 있습니다.`
    }
    if (/[\n\r\0]/.test(row.value)) {
      return '변수 값에는 줄바꿈을 넣을 수 없습니다.'
    }
  }
  return null
}

// 이름은 있는데 값이 빈 변수. 빈 값도 보낼 수 있으므로 막지는 않고 알리기만 한다.
export function emptyValueNames(variables: LoadVariable[]): string[] {
  return variables
    .filter((variable) => variable.name.trim() !== '' && variable.value === '' && variable.auto !== true)
    .map((variable) => variable.name.trim())
}

// 시작 단추 가까이에 보일 문장. 없으면 null.
export function emptyValueNote(variables: LoadVariable[]): string | null {
  const names = emptyValueNames(variables)
  return names.length === 0 ? null : `값이 빈 변수: ${names.join(', ')}. 빈 값도 보낼 수 있습니다.`
}

// 검사: 도구 경로, 시나리오 경로, 변수, 확인란 순서로 첫 문제를 돌려준다.
// 검사: 도구 경로, 시나리오(또는 주소), 변수, 확인란 순서로 고칠 것을 모두 돌려준다.
export function loadProblems(form: LoadForm): string[] {
  const problems: string[] = []
  const paths = currentPaths(form)
  if (trimPath(paths.toolPath) === '') {
    problems.push(form.tool === 'k6' ? '도구 경로(k6.exe 파일)를 입력하세요.' : '도구 경로(JMeter 폴더)를 입력하세요.')
  }
  if (isSimple(form)) {
    problems.push(...simpleProblems(form.simple, form.tool))
  } else {
    if (trimPath(paths.scriptPath) === '') {
      problems.push('시나리오 파일 경로를 입력하세요.')
    }
    const problem = variableProblem(form.variables)
    if (problem !== null) {
      problems.push(problem)
    }
  }
  if (!form.confirmed) {
    problems.push('부하를 줘도 되는 대상인지 확인하세요.')
  }
  return problems
}

export function validateLoadForm(form: LoadForm): string | null {
  return loadProblems(form)[0] ?? null
}

// 보낼 본문. 지금 화면에 있는 행만 보낸다. 가리지 않을 이름은 지금의 변수 가운데서만 고른다.
export function buildLoadBody(form: LoadForm): LoadJobBody {
  const paths = currentPaths(form)
  const simple = isSimple(form)
  const rows = simple ? [] : form.variables.filter((variable) => !isBlankRow(variable) && !isPending(variable))
  const variables: Record<string, string> = {}
  for (const row of rows) {
    variables[row.name.trim()] = row.value
  }
  const visible = rows.filter((row) => !row.hide).map((row) => row.name.trim())
  const body: LoadJobBody = {
    type: 'load',
    tool: form.tool,
    tool_path: trimPath(paths.toolPath),
    ...(simple ? { simple: simpleBody(form.simple) } : { script_path: trimPath(paths.scriptPath) }),
    variables,
    visible_variables: visible,
  }
  const target = form.targetName.trim()
  if (target !== '') {
    body.target_name = target
  }
  return body
}

// 시작에 성공했을 때만 값을 비운다. 이름과 가리기 여부는 남는다.
export function clearValues(form: LoadForm): LoadForm {
  return { ...form, variables: form.variables.map((variable) => ({ ...variable, value: '' })) }
}

// ---- 화면 상태 바꾸기: 지워진 것이 남지 않게 한다 ----

export function addVariable(form: LoadForm): LoadForm {
  const variable: LoadVariable = { id: form.nextId, name: '', value: '', hide: true }
  return { ...form, variables: [...form.variables, variable], nextId: form.nextId + 1 }
}

export function removeVariable(form: LoadForm, id: number): LoadForm {
  return { ...form, variables: form.variables.filter((variable) => variable.id !== id) }
}

export function updateVariable(form: LoadForm, id: number, patch: Partial<Omit<LoadVariable, 'id'>>): LoadForm {
  return { ...form, variables: form.variables.map((variable) => (variable.id === id ? { ...variable, ...patch } : variable)) }
}

// 도구 경로 입력. 확인란은 그대로 둔다(시나리오가 바뀌지 않았다).
export function changeToolPath(form: LoadForm, text: string): LoadForm {
  return { ...form, paths: { ...form.paths, [form.tool]: { ...currentPaths(form), toolPath: text } } }
}

// 시나리오 경로 입력. 따옴표와 공백만 다르면 같은 경로로 본다. 바뀌면 확인란을 푼다.
export function changeScript(form: LoadForm, text: string): LoadForm {
  const changed = trimPath(text) !== trimPath(currentPaths(form).scriptPath)
  return {
    ...form,
    paths: { ...form.paths, [form.tool]: { ...currentPaths(form), scriptPath: text } },
    confirmed: changed ? false : form.confirmed,
  }
}

// 간단 시나리오 입력. 주소가 바뀌거나 방식을 바꾸면 대상이 달라지므로 확인란을 푼다.
export function changeSimple(form: LoadForm, patch: Partial<SimpleForm>): LoadForm {
  const simple = { ...form.simple, ...patch }
  return { ...form, simple, confirmed: simple.url.trim() === form.simple.url.trim() ? form.confirmed : false }
}

// 주소로 연 새 측정 칸의 값(사이클 50c). undefined는 주소에 없다(기본값을 쓴다), null은 있는데 틀리다(칸을 비운다).
export type LoadPrefillValues = { url?: string | null; users?: number[] | null; seconds?: number | null }

// 주소로 채우는 것은 simple의 값과 현재 도구의 "주소" 방식뿐이다. 경로, 다른 도구의 방식, 변수, 도구, 대상 이름은 지금 값을 그대로 둔다.
// 확인란은 푼다(대상이 바뀌었을 수 있다).
export function applyLoadPrefill(current: LoadForm, prefill: LoadPrefillValues): LoadForm {
  const given: Partial<SimpleForm> = { url: prefill.url ?? '' }
  if (prefill.users !== undefined) {
    given.users = prefill.users === null ? '' : prefill.users.join(', ')
  }
  if (prefill.seconds !== undefined) {
    given.seconds = prefill.seconds === null ? '' : String(prefill.seconds)
  }
  return {
    ...current,
    useFile: { ...current.useFile, [current.tool]: false },
    simple: { ...EMPTY_LOAD_FORM.simple, ...given },
    confirmed: false,
  }
}

export function changeUseFile(form: LoadForm, useFile: boolean): LoadForm {
  if (useFile === form.useFile[form.tool]) {
    return form
  }
  return { ...form, useFile: { ...form.useFile, [form.tool]: useFile }, confirmed: false }
}

// 도구를 바꾸면 시나리오도 바뀌므로 확인란을 푼다. 각 도구의 경로는 그대로 기억한다.
export function changeTool(form: LoadForm, tool: LoadTool): LoadForm {
  if (tool === form.tool) {
    return form
  }
  return { ...form, tool, confirmed: false }
}

// 도구 확인 결과를 지금의 도구와 경로에 맞을 때만 보인다. 맞지 않으면 null.
export function checkFor(form: LoadForm, check: LoadCheck | null): string | null {
  if (check === null || check.tool !== form.tool || check.toolPath !== trimPath(currentPaths(form).toolPath)) {
    return null
  }
  return check.version
}

// ---- 도구가 없을 때: 무엇을 받아야 하는지와 진행률 ----

export const TOOL_DOWNLOAD_ID = 'load-tool-download' // 시작을 눌렀는데 도구가 없으면 이 단추로 옮긴다

// 받아야 할 것. 경로를 직접 적었으면 도구는 있는 것으로 보고 Java만 확인한다. 아직 읽지 못했으면 없다고 하지 않는다.
export function missingItems(form: LoadForm, tools: LoadTools | null): ToolItem[] {
  if (tools === null) {
    return []
  }
  const missing: ToolItem[] = []
  const tool = tools.items[form.tool]
  const typed = trimPath(currentPaths(form).toolPath)
  // 기억해 둔 경로가 내려받은 폴더인데 그 폴더를 지웠다면 다시 받아야 한다
  const deleted = typed.toLowerCase().startsWith(tool.home.toLowerCase())
  if (tool.path === null && (typed === '' || deleted)) {
    missing.push(form.tool)
  }
  if (form.tool === 'jmeter' && tools.items.java.path === null) {
    missing.push('java')
  }
  return missing
}

// 찾은 도구의 경로를 빈 칸에만 채운다. 사용자가 적은 경로는 바꾸지 않는다.
export function fillToolPaths(form: LoadForm, tools: LoadTools): LoadForm {
  let paths = form.paths
  for (const tool of ['k6', 'jmeter'] as const) {
    const found = tools.items[tool].path
    if (found !== null && trimPath(paths[tool].toolPath) === '') {
      paths = { ...paths, [tool]: { ...paths[tool], toolPath: found } }
    }
  }
  return paths === form.paths ? form : { ...form, paths }
}

export function itemNames(tools: LoadTools, items: ToolItem[]): string {
  // "JMeter와 Java": 조사가 맞도록 이름은 화면에서 부르는 짧은 말을 쓴다
  return items.map((item) => (item === 'java' ? 'Java' : tools.items[item].name)).join('와 ')
}

export function megabytes(bytes: number): string {
  return `${Math.round(bytes / 1024 / 1024)}MB`
}

// 도구 없이 시작을 눌렀을 때의 문장. 문제가 없으면 null.
export function toolProblem(form: LoadForm, tools: LoadTools | null): string | null {
  const missing = missingItems(form, tools)
  if (tools === null || missing.length === 0) {
    return null
  }
  if (tools.download.state === 'running') {
    return '부하 도구를 내려받는 중입니다. 끝난 뒤에 시작하세요.'
  }
  return `이 PC에 ${itemNames(tools, missing)}가 없습니다. "내려받기"를 누르세요.`
}

// 진행률은 받을 것 전체의 크기를 기준으로 한다.
export function downloadView(tools: LoadTools): { title: string; percent: number; detail: string } {
  const { items, item, step, received } = tools.download
  const total = items.reduce((sum, name) => sum + tools.items[name].size, 0)
  const before = item === null ? 0 : items.slice(0, items.indexOf(item)).reduce((sum, name) => sum + tools.items[name].size, 0)
  const got = before + received
  const name = item === null ? '' : itemNames(tools, [item])
  return {
    title: item === null ? '내려받을 준비를 하는 중' : step === 'extract' ? `${name} 압축을 푸는 중` : `${name} 내려받는 중`,
    percent: total === 0 ? 0 : Math.min(100, Math.floor((got / total) * 100)),
    detail: `${megabytes(got)} / ${megabytes(total)}`,
  }
}

// ---- 저장과 불러오기: 값은 저장하지 않는다. 경로는 따옴표와 공백을 뗀 값을 도구별로 저장한다 ----

type LoadPrefs = {
  v: 2
  tool: LoadTool
  paths: Record<LoadTool, LoadPaths>
  useFile: Record<LoadTool, boolean>
  simple: SimpleForm
  variables: { name: string; hide: boolean }[]
}

export function prefsOf(form: LoadForm): LoadPrefs {
  const paths = {
    k6: { toolPath: trimPath(form.paths.k6.toolPath), scriptPath: trimPath(form.paths.k6.scriptPath) },
    jmeter: { toolPath: trimPath(form.paths.jmeter.toolPath), scriptPath: trimPath(form.paths.jmeter.scriptPath) },
  }
  return {
    v: 2,
    tool: form.tool,
    paths,
    useFile: form.useFile,
    simple: { ...form.simple, url: form.simple.url.trim(), body: '' }, // 본문은 저장하지 않는다
    variables: form.variables
      .filter((variable) => variable.name.trim() !== '')
      .map((variable) => ({ name: variable.name.trim(), hide: variable.hide })),
  }
}

// 읽은 값을 검사한다. 모르는 모양(예: 이전 형식)이면 null이다. 이전 형식은 버려도 된다.
export function restorePrefs(raw: string | null): LoadPrefs | null {
  if (raw === null) {
    return null
  }
  try {
    const data: unknown = JSON.parse(raw)
    if (typeof data !== 'object' || data === null) {
      return null
    }
    const record = data as Record<string, unknown>
    if (record.v !== 2 || typeof record.paths !== 'object' || record.paths === null) {
      return null
    }
    const stored = record.paths as Record<string, unknown>
    const paths: Record<LoadTool, LoadPaths> = { k6: EMPTY_PATHS, jmeter: EMPTY_PATHS }
    for (const tool of ['k6', 'jmeter'] as const) {
      const entry = stored[tool]
      if (typeof entry === 'object' && entry !== null) {
        const item = entry as Record<string, unknown>
        paths[tool] = {
          toolPath: typeof item.toolPath === 'string' ? trimPath(item.toolPath) : '',
          scriptPath: typeof item.scriptPath === 'string' ? trimPath(item.scriptPath) : '',
        }
      }
    }
    const variables: { name: string; hide: boolean }[] = []
    if (Array.isArray(record.variables)) {
      for (const item of record.variables) {
        if (typeof item !== 'object' || item === null) {
          continue
        }
        const entry = item as Record<string, unknown>
        if (typeof entry.name === 'string' && VARIABLE_NAME.test(entry.name) && variables.length < MAX_LOAD_VARIABLES) {
          variables.push({ name: entry.name, hide: entry.hide !== false })
        }
      }
    }
    // 간단 시나리오가 없던 때에 저장한 값이면, 쓰던 .jmx가 있는 사람은 파일 방식으로 시작한다
    // 전에 저장한 값: 예전에는 JMeter만 참이나 거짓을 저장했다. 시나리오 경로가 있으면 파일 방식으로 시작한다
    const useFile: Record<LoadTool, boolean> = {
      k6: paths.k6.scriptPath !== '',
      jmeter: paths.jmeter.scriptPath !== '',
    }
    if (typeof record.useFile === 'boolean') {
      useFile.jmeter = record.useFile
    } else if (typeof record.useFile === 'object' && record.useFile !== null) {
      const item = record.useFile as Record<string, unknown>
      for (const tool of ['k6', 'jmeter'] as const) {
        if (typeof item[tool] === 'boolean') {
          useFile[tool] = item[tool] as boolean
        }
      }
    }
    const simple = { ...EMPTY_LOAD_FORM.simple }
    if (typeof record.simple === 'object' && record.simple !== null) {
      const item = record.simple as Record<string, unknown>
      for (const key of ['url', 'users', 'seconds', 'think', 'rest'] as const) {
        const text = item[key]
        if (typeof text === 'string') {
          simple[key] = text
        }
      }
    }
    return { v: 2, tool: record.tool === 'jmeter' ? 'jmeter' : 'k6', paths, useFile, simple, variables }
  } catch {
    return null
  }
}

type KeyStore = { getItem(key: string): string | null; setItem(key: string, value: string): void }

// 저장소를 읽지 못하면(개인 정보 보호 설정 등) 조용히 null이다.
export function loadPrefs(store: KeyStore | undefined): LoadPrefs | null {
  try {
    return restorePrefs(store ? store.getItem(LOAD_PREFS_KEY) : null)
  } catch {
    return null
  }
}

export function savePrefs(store: KeyStore | undefined, form: LoadForm): void {
  try {
    store?.setItem(LOAD_PREFS_KEY, JSON.stringify(prefsOf(form)))
  } catch {
    // 저장하지 못해도 측정은 된다
  }
}

// 저장된 값을 화면 상태로 바꾼다. 변수 값은 비어 있고, 확인란은 다시 체크해야 한다.
export function applyPrefs(form: LoadForm, prefs: LoadPrefs | null): LoadForm {
  if (prefs === null) {
    return form
  }
  let next: LoadForm = { ...form, tool: prefs.tool, paths: prefs.paths, useFile: prefs.useFile, simple: prefs.simple, confirmed: false }
  for (const entry of prefs.variables) {
    next = addVariable(next)
    next = updateVariable(next, next.nextId - 1, { name: entry.name, hide: entry.hide, auto: true })
  }
  return next
}

// ---- 정렬: 같은 값의 순서는 그대로 두고, 빈 값은 방향과 관계없이 항상 뒤에 둔다 ----

export type SortState = { key: string; dir: 'asc' | 'desc' } | null

export function sortRows<T>(rows: T[], value: (row: T) => string | number | null | undefined, dir: 'asc' | 'desc'): T[] {
  const present: { row: T; index: number; value: string | number }[] = []
  const empty: T[] = []
  rows.forEach((row, index) => {
    const v = value(row)
    if (v === null || v === undefined || v === '' || (typeof v === 'number' && Number.isNaN(v))) {
      empty.push(row)
    } else {
      present.push({ row, index, value: v })
    }
  })
  const sign = dir === 'asc' ? 1 : -1
  present.sort((a, b) => {
    let order: number
    if (typeof a.value === 'number' && typeof b.value === 'number') {
      order = a.value - b.value
    } else {
      order = String(a.value).localeCompare(String(b.value), 'ko', { numeric: true })
    }
    return order !== 0 ? order * sign : a.index - b.index
  })
  return [...present.map((item) => item.row), ...empty]
}

// 열 제목을 누른 결과: 다른 열이면 오름차순, 같은 열이면 방향을 바꾼다.
export function nextSort(current: SortState, key: string): SortState {
  if (current === null || current.key !== key) {
    return { key, dir: 'asc' }
  }
  return { key, dir: current.dir === 'asc' ? 'desc' : 'asc' }
}

export function ariaSort(current: SortState, key: string): 'ascending' | 'descending' | 'none' {
  if (current === null || current.key !== key) {
    return 'none'
  }
  return current.dir === 'asc' ? 'ascending' : 'descending'
}

// 목록을 자른다. 정렬은 전체를 대상으로 한 뒤에 부른다.
export function limitNames<T>(items: T[], showAll: boolean, limit: number = NAME_PAGE): { shown: T[]; hidden: number } {
  if (showAll || items.length <= limit) {
    return { shown: items, hidden: 0 }
  }
  return { shown: items.slice(0, limit), hidden: items.length - limit }
}

// ---- 비교 ----

// 묶음과 요청 이름은 이름이 같아도 섞이지 않는다. 같은 이름의 묶음과 요청도 group 값으로 구별한다.
export const MIXED_NOTE = '이 측정은 묶음과 개별 요청을 함께 센 값일 수 있습니다. 묶음 이름의 줄을 보세요.'

// JMeter 시나리오 파일 결과인데 묶음 정보가 없는 옛 결과다. 묶음과 요청이 섞였을 수 있다. 주소만 넣기는 묶음이 없다.
export function isMixedOldResult(tool: string, simple: boolean, result: { groups?: unknown }): boolean {
  return tool === 'jmeter' && !simple && result.groups === undefined
}

// 2xx나 3xx 응답 코드인데 실패로 센 요청은 그 사실을 적는다.
export function codeLabel(code: string): string {
  return /^[23]\d\d$/.test(code) ? `${code}(실패로 판정)` : code
}

// 실패 코드 칸: "403 × 12, 500 × 3". 없거나 옛 결과면 "-"다(0으로 채우지 않는다).
export function codesText(codes: { code: string; count: number }[] | undefined): string {
  if (!codes || codes.length === 0) {
    return '-'
  }
  return codes.map((item) => `${codeLabel(item.code)} × ${item.count}`).join(', ')
}

export type LoadCompareRow = {
  group: 'overall' | 'name' | 'group' // 전체 행, 요청 이름 행, 묶음 행을 구별한다(이름이 같아도 겹치지 않는다)
  name: string
  field: keyof LoadSummary // 값의 형식을 정한다
  metric: string // 화면에 쓸 이름
  base: number | null
  other: number | null
  diff: number | null // 비교 − 기준
  percent: number | null // 기준이 0이거나 한쪽이 없으면 null
  basisDiffers?: boolean // 초당 요청 수: 한쪽은 옛 결과이고 한쪽은 새 결과라 계산 기준이 다르다
}

// 비교하는 지표. 전체와 요청 이름별 모두 이 순서다.
const LOAD_COMPARE_FIELDS: { key: keyof LoadSummary; label: string }[] = [
  { key: 'count', label: '요청 수' },
  { key: 'failed', label: '실패 수' },
  { key: 'failure_percent', label: '실패율(%)' },
  { key: 'rps', label: '초당 요청 수' },
  { key: 'avg', label: '평균(ms)' },
  { key: 'median', label: '중앙값(ms)' },
  { key: 'p95', label: '95백분위(ms)' },
  { key: 'p99', label: '99백분위(ms)' },
  { key: 'max', label: '최대(ms)' },
]

function compareFields(group: LoadCompareRow['group'], name: string, base: LoadSummary | null, other: LoadSummary | null): LoadCompareRow[] {
  return LOAD_COMPARE_FIELDS.map(({ key, label }) => {
    const baseValue = base ? base[key] : null
    const otherValue = other ? other[key] : null
    const b = typeof baseValue === 'number' ? baseValue : null
    const o = typeof otherValue === 'number' ? otherValue : null
    const diff = b !== null && o !== null ? o - b : null
    const percent = diff !== null && b !== null && b !== 0 ? (diff / b) * 100 : null
    // 옛 결과에는 rate_seconds 키가 없다. 한쪽만 있으면 계산 기준이 다르다
    const basisDiffers = key === 'rps' && base !== null && other !== null && ('rate_seconds' in base) !== ('rate_seconds' in other)
    return { group, name, field: key, metric: group === 'group' ? groupMetric(key, label) : label, base: b, other: o, diff, percent, basisDiffers }
  })
}

// 묶음 행은 실행을 센 값이다. 요청 수와 초당 요청 수의 이름만 바꾼다.
function groupMetric(key: keyof LoadSummary, label: string): string {
  if (key === 'count') {
    return '실행 수'
  }
  if (key === 'rps') {
    return '초당 실행 수'
  }
  return label
}

// 옛 JMeter 결과 한쪽의 값을 반대쪽 묶음 행에 맞춘다. 저장된 결과는 바꾸지 않고 비교 화면에서만 옮긴다.
// 옛 쪽의 요청 이름이 새 쪽의 묶음 이름과 같고, 새 쪽의 요청 이름에는 없을 때만 옮긴다.
// 새 쪽에도 같은 이름의 요청이 있으면 옛 값이 묶음인지 요청인지 구분할 수 없으므로 옮기지 않는다.
// 둘 다 옛 결과이거나 둘 다 새 결과면 그대로 둔다.
export function alignOldGroups(
  base: LoadResult | null,
  other: LoadResult | null,
  baseMixed: boolean,
  otherMixed: boolean,
): { base: LoadResult | null; other: LoadResult | null } {
  if (base === null || other === null || baseMixed === otherMixed) {
    return { base, other }
  }
  const oldIsBase = baseMixed
  const old = oldIsBase ? base : other
  const fresh = oldIsBase ? other : base
  const freshGroups = fresh.groups ?? []
  const freshRequests = new Set(fresh.names.map((item) => item.name))
  const oldByName = new Map<string, LoadName>(old.names.map((item) => [item.name, item]))
  const moved = new Map<string, LoadName>()
  for (const group of freshGroups) {
    const oldItem = oldByName.get(group.name)
    if (oldItem !== undefined && !freshRequests.has(group.name)) {
      moved.set(group.name, oldItem)
    }
  }
  if (moved.size === 0) {
    return { base, other }
  }
  const adjusted: LoadResult = {
    ...old,
    groups: [...(old.groups ?? []), ...moved.values()],
    names: old.names.filter((item) => !moved.has(item.name)),
  }
  return oldIsBase ? { base: adjusted, other } : { base, other: adjusted }
}

// 두 결과의 요청 이름을 순서대로 모은다. 기준의 순서가 먼저이고, 비교에만 있는 이름이 뒤에 온다.
export function unionNames(base: LoadResult | null, other: LoadResult | null): string[] {
  return unionOf(base?.names ?? [], other?.names ?? [])
}

// 두 목록의 이름을 앞에 온 순서대로 모은다(이름이 겹치면 한 번만).
function unionOf(first: LoadName[], second: LoadName[]): string[] {
  const seen = new Set<string>()
  const names: string[] = []
  for (const item of [...first, ...second]) {
    if (!seen.has(item.name)) {
      seen.add(item.name)
      names.push(item.name)
    }
  }
  return names
}

// 전체 행 다음에 요청 이름별 행. 이름마다 찾기는 Map으로 한다(이름이 많아도 빠르다).
// 한쪽에만 있는 이름은 그쪽 값이 null이다(화면에서 "-").
export function loadCompareRows(base: LoadResult | null, other: LoadResult | null, names?: string[]): LoadCompareRow[] {
  // 묶음 행을 맨 앞에 둔다. 묶음이 없는 옛 결과는 묶음 행이 없다.
  const rows: LoadCompareRow[] = []
  const baseGroups = new Map<string, LoadName>((base?.groups ?? []).map((item) => [item.name, item]))
  const otherGroups = new Map<string, LoadName>((other?.groups ?? []).map((item) => [item.name, item]))
  for (const name of unionOf(base?.groups ?? [], other?.groups ?? [])) {
    rows.push(...compareFields('group', name, baseGroups.get(name) ?? null, otherGroups.get(name) ?? null))
  }
  rows.push(...compareFields('overall', '전체', base?.overall ?? null, other?.overall ?? null))
  const baseByName = new Map<string, LoadName>((base?.names ?? []).map((item) => [item.name, item]))
  const otherByName = new Map<string, LoadName>((other?.names ?? []).map((item) => [item.name, item]))
  for (const name of names ?? unionNames(base, other)) {
    rows.push(...compareFields('name', name, baseByName.get(name) ?? null, otherByName.get(name) ?? null))
  }
  return rows
}

// 측정 하나를 비교 목록에 올릴 수 있는지. 진행 중이면 안 되고, 장비 지표가 있거나 부하 측정이어야 한다.
export function comparableRun(run: { status: string; has_devices: boolean; job_type?: string | null }): boolean {
  return run.status !== 'running' && (run.has_devices || run.job_type === 'load')
}

export function compareReason(run: { status: string; has_devices: boolean; job_type?: string | null }): string | undefined {
  if (run.status === 'running') {
    return '진행 중인 측정은 고를 수 없습니다.'
  }
  return comparableRun(run) ? undefined : '장비 지표가 없어 비교할 수 없습니다.'
}

// 두 측정을 비교할 때 무엇을 보여 줄지. 부하 결과 표와 부하 그래프는 둘 다 부하 측정일 때만,
// 한쪽만 부하 측정이면 장비 비교만 하고 그 이유를 알린다.
export function compareScope(
  base: { has_devices: boolean; job_type?: string | null },
  other: { has_devices: boolean; job_type?: string | null },
): { loadTable: boolean; notice: string | null } {
  const baseLoad = base.job_type === 'load'
  const otherLoad = other.job_type === 'load'
  if (baseLoad && otherLoad) {
    return { loadTable: true, notice: null }
  }
  if (baseLoad !== otherLoad) {
    return {
      loadTable: false,
      notice: '한쪽만 부하 측정이어서 부하 결과는 비교하지 않았습니다. 장비 비교만 보여 줍니다.',
    }
  }
  return { loadTable: false, notice: null }
}

// 비교 그래프의 키. 부하 대상은 측정마다 하나이므로 이름과 관계없이 한 그래프에 겹친다.
// 둘 다 부하 측정일 때만 부하 그래프를 그리고, 부하 키는 하나만 남긴다.
export function compareGraphKeys<K extends { kind: string }>(keys: K[], bothLoad: boolean): K[] {
  let seenLoad = false
  return keys.filter((key) => {
    if (key.kind !== 'load') {
      return true
    }
    if (!bothLoad || seenLoad) {
      return false
    }
    seenLoad = true
    return true
  })
}

// 측정의 부하 대상 이름. 부하 측정이 아니면 null이다.
export function loadTargetName(run: { targets: { name: string; kind: string }[] }): string | null {
  return run.targets.find((target) => target.kind === 'load')?.name ?? null
}

// ---- 부하 지표 ----

// 진행 중 화면에 그리는 부하 지표. 지시서의 목록(초당 요청 수, 평균 응답 시간, 실패율, 동시 사용자 수)이다.
export const LIVE_LOAD_METRICS = [
  { metric: 'load_requests_per_sec', label: '초당 요청 수', percent: false },
  { metric: 'load_response_avg_ms', label: '평균 응답 시간(ms)', percent: false },
  { metric: 'load_error_percent', label: '실패율(%)', percent: true },
  { metric: 'load_users', label: '동시 사용자 수', percent: false },
]

// 겹쳐 보기에서 고를 수 있는 부하 지표와 단위. 한 그래프는 한 단위만 가진다.
export const LOAD_GRAPH_METRICS: { metric: string; label: string; percent: boolean }[] = [
  ...LIVE_LOAD_METRICS.slice(0, 2),
  { metric: 'load_response_p95_ms', label: '95백분위 응답 시간(ms)', percent: false },
  ...LIVE_LOAD_METRICS.slice(2),
]

// 측정에서 실제로 값이 있는 부하 지표. 값이 없는 지표는 고르기에도 그래프에도 나오지 않는다.
export function availableLoadMetrics(stats: RunStats | null, loadName: string | null): string[] {
  if (stats === null || loadName === null) {
    return []
  }
  const target = stats.targets.find((item) => item.name === loadName)
  if (!target) {
    return []
  }
  return LOAD_GRAPH_METRICS.map((item) => item.metric).filter((metric) => target.metrics[metric] !== undefined)
}

// 장비 지표의 순서. 고른 장비 가운데 어느 하나라도 잰 지표만 고르기에 나온다.
export const DEVICE_METRIC_ORDER = [
  'cpu_percent',
  'mem_percent',
  'disk_read_bytes_per_sec',
  'disk_write_bytes_per_sec',
  'net_recv_bytes_per_sec',
  'net_sent_bytes_per_sec',
]

export function availableDeviceMetrics(stats: RunStats | null, deviceNames: string[]): string[] {
  if (stats === null) {
    return []
  }
  const measured = stats.targets.filter((item) => deviceNames.includes(item.name))
  return DEVICE_METRIC_ORDER.filter((metric) => measured.some((item) => item.metrics[metric] !== undefined))
}

// 겹쳐 보기 구역을 어떻게 보일지. 값이 하나도 없는 구역은 숨기고, 장비가 없으면 장비 고르기도 숨긴다.
export function overlayPlan(input: {
  loadMetrics: string[]
  deviceMetrics: string[]
  hasDevices: boolean
}): { showLoad: boolean; showDevices: boolean; title: string; loadPicks: string[]; devicePicks: string[] } {
  const showLoad = input.loadMetrics.length > 0
  const showDevices = input.hasDevices && input.deviceMetrics.length > 0
  return {
    showLoad,
    showDevices,
    title: showDevices ? '부하와 장비 그래프' : '부하 그래프',
    loadPicks: input.loadMetrics,
    devicePicks: showDevices ? input.deviceMetrics : [],
  }
}

// ---- 겹쳐 보기의 확대 ----

// 확대한 범위. 측정 전체 구간과 1초 안에서 같으면 확대가 아니다(null).
// 끝이 시작보다 늦지 않거나 값이 없으면 확대가 아니다.
export function zoomOf(min: number | null | undefined, max: number | null | undefined, measured: Range | undefined): Range | null {
  if (min === null || min === undefined || max === null || max === undefined || Number.isNaN(min) || Number.isNaN(max) || max <= min) {
    return null
  }
  if (measured === undefined) {
    return [min, max]
  }
  if (Math.abs(min - measured[0]) < 1 && Math.abs(max - measured[1]) < 1) {
    return null
  }
  return [min, max]
}

export function sameRange(a: Range | null, b: Range | null): boolean {
  if (a === null || b === null) {
    return a === b
  }
  return a[0] === b[0] && a[1] === b[1]
}

// 자료의 가로축 양 끝에 측정 시작과 끝을 값 없이 덧붙인다. 두 번 눌러 되돌릴 때 uPlot이 쓰는 범위가 측정 전체 구간이 된다.
// 세로 값은 null이라 선을 그리지 않는다. 자료가 구간 밖에 있으면 그대로 둔다.
export function padToRange(data: uPlot.AlignedData, range: Range | undefined): uPlot.AlignedData {
  const xs = data[0] as number[]
  if (range === undefined || xs.length === 0 || range[0] > xs[0] || range[1] < xs[xs.length - 1]) {
    return data
  }
  const padded: unknown[] = [
    [range[0], ...xs, range[1]],
    ...data.slice(1).map((series) => [null, ...(series as (number | null)[]), null]),
  ]
  return padded as uPlot.AlignedData
}

// 가로축 범위: 측정 구간. 끝이 시작보다 늦어야 범위가 있다.
export function sharedRange(startSec: number | null, endSec: number | null): Range | undefined {
  if (startSec === null || endSec === null || endSec <= startSec) {
    return undefined
  }
  return [startSec, endSec]
}

// 겹쳐 보기의 동기화 키. uPlot은 같은 키의 그래프끼리 가로축을 맞추고 마우스 위치를 공유한다. 세로축은 맞추지 않는다.
export const OVERLAY_SYNC_KEY = 'perfmanager-load-overlay'

export function isLoadRun(job: { type?: string } | null | undefined): boolean {
  return job?.type === 'load'
}

// ---- 최근 시나리오(사이클 27): 도구마다 5개까지, 시작에 성공한 경로만 브라우저에 남긴다 ----

export const RECENT_SCENARIOS_KEY = 'perfmanager.scenario.recent'
export const RECENT_SCENARIO_LIMIT = 5
export type RecentScenarios = Record<LoadTool, string[]>

const NO_RECENT: RecentScenarios = { k6: [], jmeter: [] }

function pathList(value: unknown): string[] {
  if (!Array.isArray(value)) {
    return []
  }
  return value
    .filter((item): item is string => typeof item === 'string' && item.trim() !== '' && item.length <= 1000)
    .slice(0, RECENT_SCENARIO_LIMIT)
}

// 저장된 값이 깨졌으면 빈 목록으로 본다.
export function readRecentScenarios(raw: string | null): RecentScenarios {
  if (raw === null) {
    return NO_RECENT
  }
  try {
    const parsed: unknown = JSON.parse(raw)
    if (typeof parsed !== 'object' || parsed === null) {
      return NO_RECENT
    }
    const record = parsed as Record<string, unknown>
    return { k6: pathList(record.k6), jmeter: pathList(record.jmeter) }
  } catch {
    return NO_RECENT
  }
}

// 가장 최근 경로를 맨 앞에 둔다. 같은 경로는 한 번만 남는다.
export function rememberScenario(list: RecentScenarios, tool: LoadTool, path: string): RecentScenarios {
  const clean = trimPath(path)
  if (clean === '') {
    return list
  }
  const rest = list[tool].filter((item) => item !== clean)
  return { ...list, [tool]: [clean, ...rest].slice(0, RECENT_SCENARIO_LIMIT) }
}

// ---- 시나리오 변수 이름 채우기(사이클 28): 아직 없는 이름만 빈 값으로 넣는다 ----

// dismissed는 사용자가 지운 이름이다. 다시 찾아도 넣지 않는다.
export function withFoundNames(form: LoadForm, names: string[], dismissed: string[]): LoadForm {
  const have = new Set(form.variables.map((variable) => variable.name.trim()))
  const add = names.filter((name) => !have.has(name) && !dismissed.includes(name))
  if (add.length === 0) {
    return form
  }
  let nextId = form.nextId
  const rows: LoadVariable[] = add.map((name) => ({ id: nextId++, name, value: '', hide: true, auto: true }))
  return { ...form, variables: [...form.variables, ...rows], nextId }
}
