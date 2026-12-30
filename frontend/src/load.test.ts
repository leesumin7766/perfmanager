import { describe, expect, it } from 'vitest'
import type { LoadResult, LoadSummary, RunStats } from './api'
import {
  EMPTY_LOAD_FORM,
  LIVE_LOAD_METRICS,
  LOAD_GRAPH_METRICS,
  LOAD_PREFS_KEY,
  OVERLAY_SYNC_KEY,
  addVariable,
  applyPrefs,
  ariaSort,
  availableDeviceMetrics,
  availableLoadMetrics,
  buildLoadBody,
  changeScript,
  changeTool,
  changeToolPath,
  checkFor,
  clearValues,
  comparableRun,
  compareGraphKeys,
  compareReason,
  compareScope,
  emptyValueNames,
  emptyValueNote,
  limitNames,
  loadCompareRows,
  loadPrefs,
  loadTargetName,
  nextSort,
  overlayPlan,
  padToRange,
  prefsOf,
  removeVariable,
  restorePrefs,
  sameRange,
  savePrefs,
  sharedRange,
  sortRows,
  trimPath,
  unionNames,
  updateVariable,
  validateLoadForm,
  variableProblem,
  zoomOf,
  type LoadForm,
} from './load'

// 파일 경로가 채워진 화면 상태. 도구마다 따로 있다.
const filled = (overrides: Partial<LoadForm> = {}): LoadForm => ({
  ...EMPTY_LOAD_FORM,
  paths: {
    k6: { toolPath: 'C:\\tools\\k6\\k6.exe', scriptPath: 'D:\\scenario\\main.js' },
    jmeter: { toolPath: '', scriptPath: '' },
  },
  useFile: { k6: true, jmeter: false }, // 이 시험들은 시나리오 파일 방식이다
  confirmed: true,
  ...overrides,
})

// 메모리 저장소. 저장한 내용을 그대로 볼 수 있다.
function memoryStore(initial: Record<string, string> = {}) {
  const data = new Map(Object.entries(initial))
  return {
    data,
    getItem: (key: string) => data.get(key) ?? null,
    setItem: (key: string, value: string) => void data.set(key, value),
  }
}

function summary(overrides: Partial<LoadSummary> = {}): LoadSummary {
  return {
    count: 100,
    failed: 5,
    failure_percent: 5,
    avg: 20,
    median: 18,
    p95: 40,
    p99: 60,
    max: 90,
    rps: 10,
    ...overrides,
  }
}

function result(overall: Partial<LoadSummary>, names: { name: string; summary: Partial<LoadSummary> }[] = []): LoadResult {
  return {
    tool: 'k6',
    overall: summary(overall),
    names: names.map((item) => ({ name: item.name, ...summary(item.summary) })),
    late_samples: 0,
    unpaired_requests: 0,
    threshold_failed: false,
  }
}

function stats(targets: { name: string; metrics: string[] }[]): RunStats {
  return {
    run_id: 1,
    targets: targets.map((target) => ({
      name: target.name,
      gaps: [],
      metrics: Object.fromEntries(target.metrics.map((metric) => [metric, { count: 1, avg: 1, max: 1, p95: 1 }])),
    })),
  }
}

describe('경로의 따옴표와 공백 떼기', () => {
  it('탐색기의 "경로로 복사"에 붙는 큰따옴표와 공백을 뗀다', () => {
    expect(trimPath('"C:\\tools\\k6\\k6.exe"')).toBe('C:\\tools\\k6\\k6.exe')
    expect(trimPath('  "D:\\시나리오 폴더\\main.js"  ')).toBe('D:\\시나리오 폴더\\main.js')
    expect(trimPath('" C:\\a.js "')).toBe('C:\\a.js')
  })

  it('따옴표가 한쪽에만 있거나 경로 가운데 있으면 그대로 둔다', () => {
    expect(trimPath('"C:\\a.js')).toBe('"C:\\a.js')
    expect(trimPath('C:\\a b.js')).toBe('C:\\a b.js')
  })
})

describe('변수 검사와 보낼 본문', () => {
  it('이름 규칙, 중복, 값 길이, 줄바꿈을 검사한다. 값은 문장에 넣지 않는다', () => {
    const problem = variableProblem([{ id: 1, name: '1bad', value: 'SECRET-VALUE', hide: true }])
    expect(problem).toBe('변수 이름은 영문이나 밑줄로 시작하고 영문, 숫자, 밑줄, 점만 쓸 수 있습니다.')
    expect(problem).not.toContain('SECRET-VALUE')
    expect(variableProblem([
      { id: 1, name: 'A', value: '1', hide: true },
      { id: 2, name: 'A', value: '2', hide: true },
    ])).toContain('두 번')
    expect(variableProblem([{ id: 1, name: 'A', value: 'x'.repeat(1001), hide: true }])).toContain('1000자')
    expect(variableProblem([{ id: 1, name: 'A', value: 'x\ny', hide: true }])).toContain('줄바꿈')
  })

  it('이름이 없는 값은 막고, 완전히 빈 행은 없는 것으로 본다', () => {
    expect(variableProblem([{ id: 1, name: '', value: 'x', hide: true }])).toContain('변수 이름을 입력하세요')
    expect(variableProblem([{ id: 1, name: '', value: '', hide: true }])).toBeNull()
  })

  it('가리지 않을 변수는 visible_variables에만 들어간다. 빈 행과 지운 행은 본문에 없다', () => {
    let form = filled()
    form = addVariable(form)
    form = updateVariable(form, 1, { name: 'BASE_URL', value: 'http://a.test', hide: false })
    form = addVariable(form)
    form = updateVariable(form, 2, { name: 'TOKEN', value: 'abc', hide: true })
    form = addVariable(form)
    form = addVariable(form)
    form = updateVariable(form, 4, { name: 'OLD', value: 'gone', hide: false })
    form = removeVariable(form, 4)
    const body = buildLoadBody(form)
    expect(body.variables).toEqual({ BASE_URL: 'http://a.test', TOKEN: 'abc' })
    expect(body.visible_variables).toEqual(['BASE_URL'])
    expect(JSON.stringify(body)).not.toContain('OLD')
  })

  it('대상 이름이 비었으면 본문에서 뺀다. 경로는 따옴표를 뗀 값으로 보낸다', () => {
    const form = filled({ targetName: '  ' })
    form.paths.k6 = { toolPath: '"C:\\k6.exe"', scriptPath: '"D:\\main.js"' }
    const body = buildLoadBody(form)
    expect(body.target_name).toBeUndefined()
    expect(body.tool_path).toBe('C:\\k6.exe')
    expect(body.script_path).toBe('D:\\main.js')
    expect(buildLoadBody(filled({ targetName: ' 로그인 ' })).target_name).toBe('로그인')
  })

  it('검사 순서: 도구 경로, 시나리오, 변수, 확인란', () => {
    expect(validateLoadForm(filled({ paths: { k6: { toolPath: '  ', scriptPath: 'D:\\m.js' }, jmeter: { toolPath: '', scriptPath: '' } } }))).toContain('도구 경로(k6.exe 파일)')
    expect(validateLoadForm(changeTool(filled(), 'jmeter'))).toContain('도구 경로(JMeter 폴더)')
    expect(validateLoadForm(filled({ paths: { k6: { toolPath: 'C:\\k6.exe', scriptPath: '' }, jmeter: { toolPath: '', scriptPath: '' } } }))).toContain('시나리오')
    expect(validateLoadForm(filled({ confirmed: false }))).toContain('부하를 줘도 되는 대상인지 확인하세요.')
    expect(validateLoadForm(filled())).toBeNull()
  })
})

describe('빈 값과 시작 뒤의 값 비우기', () => {
  it('이름은 있는데 값이 빈 변수를 알린다. 빈 값도 보낼 수 있으므로 검사는 통과한다', () => {
    let form = filled()
    form = addVariable(form)
    // 24단계: 가리기를 켠 변수(새 변수의 기본값)는 비어 있으면 시작을 막는다. 가리지 않는 변수만 안내한다.
    form = updateVariable(form, 1, { name: 'TOKEN', value: '', hide: false })
    form = addVariable(form)
    form = updateVariable(form, 2, { name: 'BASE', value: 'http://a' })
    expect(emptyValueNames(form.variables)).toEqual(['TOKEN'])
    expect(emptyValueNote(form.variables)).toBe('값이 빈 변수: TOKEN. 빈 값도 보낼 수 있습니다.')
    expect(validateLoadForm(form)).toBeNull()
    expect(emptyValueNote([])).toBeNull()
    expect(validateLoadForm(updateVariable(form, 1, { hide: true }))).toBe(
      "변수 'TOKEN'의 값이 비어 있습니다. 비워 두려면 '결과에서 가리기'를 끄세요.",
    )
  })

  it('시작에 성공했을 때만 값을 비운다. 이름과 가리기 여부는 남는다', () => {
    let form = filled()
    form = addVariable(form)
    form = updateVariable(form, 1, { name: 'TOKEN', value: 'secret-1', hide: true })
    const cleared = clearValues(form)
    expect(cleared.variables).toEqual([{ id: 1, name: 'TOKEN', value: '', hide: true }])
    expect(form.variables[0].value).toBe('secret-1') // 원래 상태는 그대로
  })
})

describe('화면 상태: 도구마다 따로, 지워진 것은 남지 않는다', () => {
  it('k6 → JMeter → k6로 바꿔도 k6 경로와 시나리오가 남는다', () => {
    let form = filled()
    form = changeTool(form, 'jmeter')
    expect(currentPathsOf(form).toolPath).toBe('')
    form = changeToolPath(form, 'C:\\jm')
    form = changeTool(form, 'k6')
    expect(form.paths.k6.toolPath).toBe('C:\\tools\\k6\\k6.exe')
    expect(form.paths.k6.scriptPath).toBe('D:\\scenario\\main.js')
    expect(form.paths.jmeter.toolPath).toBe('C:\\jm')
  })

  it('도구를 바꾸면 확인란을 푼다. 같은 도구를 고르면 그대로 둔다', () => {
    const form = filled()
    expect(changeTool(form, 'jmeter').confirmed).toBe(false)
    expect(changeTool(form, 'k6')).toBe(form)
  })

  it('시나리오 경로가 바뀌면 확인란을 푼다. 따옴표만 다르면 그대로 둔다', () => {
    const form = filled()
    expect(changeScript(form, 'D:\\other.js').confirmed).toBe(false)
    expect(changeScript(form, '"D:\\scenario\\main.js"').confirmed).toBe(true)
  })

  it('도구 확인 결과는 같은 도구와 같은 경로일 때만 보인다', () => {
    const form = filled()
    const check = { tool: 'k6' as const, toolPath: 'C:\\tools\\k6\\k6.exe', version: 'k6 v0.50.0' }
    expect(checkFor(form, check)).toBe('k6 v0.50.0')
    expect(checkFor(changeToolPath(form, 'C:\\other\\k6.exe'), check)).toBeNull()
    expect(checkFor(changeTool(form, 'jmeter'), check)).toBeNull()
    expect(checkFor(form, null)).toBeNull()
  })

  it('지운 변수의 이름과 값은 화면 상태에 남지 않는다', () => {
    let form = addVariable(filled())
    form = updateVariable(form, 1, { name: 'X', value: 'v' })
    form = removeVariable(form, 1)
    expect(form.variables).toEqual([])
    expect(JSON.stringify(form)).not.toContain('"X"')
  })
})

describe('저장과 불러오기: 변수 값은 저장하지 않고, 경로는 도구별로 따옴표를 뗀 값을 저장한다', () => {
  it('저장한 내용에 변수 값이 없고, 가리기 여부와 이름만 남는다', () => {
    let form = filled()
    form = addVariable(form)
    form = updateVariable(form, 1, { name: 'TOKEN', value: 'super-secret-value', hide: true })
    form = addVariable(form)
    form = updateVariable(form, 2, { name: 'BASE_URL', value: 'http://app.test', hide: false })
    const store = memoryStore()
    savePrefs(store, form)
    const saved = store.data.get(LOAD_PREFS_KEY) ?? ''
    expect(saved).not.toContain('super-secret-value')
    expect(saved).not.toContain('http://app.test')
    expect(JSON.parse(saved).variables).toEqual([
      { name: 'TOKEN', hide: true },
      { name: 'BASE_URL', hide: false },
    ])
  })

  it('경로는 따옴표와 공백을 뗀 값으로, 도구마다 따로 저장한다', () => {
    const form = filled()
    form.paths.k6 = { toolPath: '  "C:\\k6.exe"  ', scriptPath: '"D:\\m.js"' }
    form.paths.jmeter = { toolPath: '"C:\\jm"', scriptPath: 'C:\\p.jmx' }
    const prefs = prefsOf(form)
    expect(prefs.paths).toEqual({
      k6: { toolPath: 'C:\\k6.exe', scriptPath: 'D:\\m.js' },
      jmeter: { toolPath: 'C:\\jm', scriptPath: 'C:\\p.jmx' },
    })
  })

  it('불러오면 도구별 경로가 돌아오고, 값은 비어 있고, 확인란은 다시 체크해야 한다', () => {
    const store = memoryStore()
    savePrefs(store, changeToolPath(filled(), 'C:\\k6-saved.exe'))
    const restored = applyPrefs(EMPTY_LOAD_FORM, loadPrefs(store))
    expect(restored.paths.k6.toolPath).toBe('C:\\k6-saved.exe')
    expect(restored.paths.k6.scriptPath).toBe('D:\\scenario\\main.js')
    expect(restored.confirmed).toBe(false)
  })

  it('이전 형식으로 저장된 것은 버린다', () => {
    const old = JSON.stringify({ tool: 'k6', toolPath: 'C:\\old.exe', scriptPath: 'D:\\old.js', variables: [] })
    expect(restorePrefs(old)).toBeNull()
    expect(loadPrefs(memoryStore({ [LOAD_PREFS_KEY]: old }))).toBeNull()
  })

  it('읽지 못하면 조용히 빈 칸이다', () => {
    expect(loadPrefs(memoryStore({ [LOAD_PREFS_KEY]: '{깨진 값' }))).toBeNull()
    expect(loadPrefs(memoryStore({ [LOAD_PREFS_KEY]: '"문자열"' }))).toBeNull()
    expect(loadPrefs(undefined)).toBeNull()
    const throwing = { getItem: () => { throw new Error('막힘') }, setItem: () => {} }
    expect(loadPrefs(throwing)).toBeNull()
    expect(() => savePrefs(throwing, EMPTY_LOAD_FORM)).not.toThrow()
  })

  it('이상한 변수 이름은 버린다', () => {
    const raw = JSON.stringify({ v: 2, tool: 'k6', paths: {}, variables: [{ name: '1x' }, { name: 'OK', hide: false }, 5] })
    expect(restorePrefs(raw)?.variables).toEqual([{ name: 'OK', hide: false }])
  })

  it('저장할 때 빈 이름의 행은 뺀다', () => {
    expect(prefsOf(addVariable(filled())).variables).toEqual([])
  })
})

describe('정렬', () => {
  const rows = [
    { name: 'b', value: 3 },
    { name: 'a', value: null },
    { name: 'c', value: 1 },
    { name: 'd', value: 3 },
    { name: 'e', value: undefined },
  ]

  it('오름차순과 내림차순 모두 빈 값은 맨 뒤다', () => {
    expect(sortRows(rows, (row) => row.value, 'asc').map((row) => row.name)).toEqual(['c', 'b', 'd', 'a', 'e'])
    expect(sortRows(rows, (row) => row.value, 'desc').map((row) => row.name)).toEqual(['b', 'd', 'c', 'a', 'e'])
  })

  it('같은 값은 원래 순서를 지킨다', () => {
    const sorted = sortRows(rows, (row) => row.value, 'desc')
    expect(sorted.indexOf(rows[0])).toBeLessThan(sorted.indexOf(rows[3]))
  })

  it('글자는 한국어 순서로, 숫자 글자도 자연스럽게', () => {
    const names = [{ n: '요청10' }, { n: '요청2' }, { n: '가' }]
    expect(sortRows(names, (row) => row.n, 'asc').map((row) => row.n)).toEqual(['가', '요청2', '요청10'])
  })

  it('열 제목을 누르면 다른 열은 오름차순, 같은 열은 방향을 바꾼다. aria-sort로 알린다', () => {
    let state = nextSort(null, 'avg')
    expect(state).toEqual({ key: 'avg', dir: 'asc' })
    expect(ariaSort(state, 'avg')).toBe('ascending')
    state = nextSort(state, 'avg')
    expect(ariaSort(state, 'avg')).toBe('descending')
    state = nextSort(state, 'p95')
    expect(state).toEqual({ key: 'p95', dir: 'asc' })
    expect(ariaSort(state, 'avg')).toBe('none')
  })

  it('목록은 정렬을 전체에 한 뒤 자른다. 모두 보기는 전체를 보인다', () => {
    const items = Array.from({ length: 120 }, (_, index) => index)
    const first = limitNames(items, false)
    expect(first.shown).toHaveLength(50)
    expect(first.hidden).toBe(70)
    expect(limitNames(items, true)).toEqual({ shown: items, hidden: 0 })
    expect(limitNames([1, 2], false)).toEqual({ shown: [1, 2], hidden: 0 })
  })
})

describe('비교 차이', () => {
  it('전체 행의 차이와 증감률을 계산한다', () => {
    const rows = loadCompareRows(result({ avg: 20 }), result({ avg: 30 }))
    const avg = rows.find((row) => row.group === 'overall' && row.metric === '평균(ms)')
    expect(avg).toMatchObject({ base: 20, other: 30, diff: 10, percent: 50 })
  })

  it('기준이 0이면 증감률은 null이다', () => {
    const rows = loadCompareRows(result({ failed: 0, failure_percent: 0 }), result({ failed: 4, failure_percent: 4 }))
    const failed = rows.find((row) => row.group === 'overall' && row.metric === '실패 수')
    expect(failed).toMatchObject({ base: 0, other: 4, diff: 4, percent: null })
  })

  it('요청 이름은 같은 이름끼리 비교하고, 한쪽에만 있으면 그쪽은 null이다', () => {
    const base = result({}, [{ name: '로그인', summary: { avg: 10 } }, { name: '기준만', summary: { avg: 5 } }])
    const other = result({}, [{ name: '로그인', summary: { avg: 15 } }, { name: '비교만', summary: { avg: 7 } }])
    const rows = loadCompareRows(base, other)
    const login = rows.find((row) => row.group === 'name' && row.name === '로그인' && row.metric === '평균(ms)')
    expect(login).toMatchObject({ base: 10, other: 15, diff: 5, percent: 50 })
    const onlyBase = rows.find((row) => row.name === '기준만' && row.metric === '평균(ms)')
    expect(onlyBase).toMatchObject({ base: 5, other: null, diff: null, percent: null })
    const onlyOther = rows.find((row) => row.name === '비교만' && row.metric === '평균(ms)')
    expect(onlyOther).toMatchObject({ base: null, other: 7, diff: null, percent: null })
    expect(rows.filter((row) => row.group === 'name' && row.name === '로그인')).toHaveLength(9)
  })

  it('요청 이름이 "전체"여도 전체 행과 key가 겹치지 않는다', () => {
    const base = result({ avg: 1 }, [{ name: '전체', summary: { avg: 2 } }])
    const rows = loadCompareRows(base, base)
    const keys = rows.map((row) => `${row.group}:${row.name}:${row.field}`)
    expect(new Set(keys).size).toBe(keys.length)
  })

  it('요청 이름 목록은 기준 순서가 먼저이고 중복이 없다', () => {
    const base = result({}, [{ name: 'a', summary: {} }, { name: 'b', summary: {} }])
    const other = result({}, [{ name: 'b', summary: {} }, { name: 'c', summary: {} }])
    expect(unionNames(base, other)).toEqual(['a', 'b', 'c'])
  })

  it('이름이 많아도 찾기는 Map으로 해서 빠르다', () => {
    const many = Array.from({ length: 5000 }, (_, index) => ({ name: `주소/${index}`, summary: { avg: index } }))
    const base = result({}, many)
    const other = result({}, many)
    const started = performance.now()
    const rows = loadCompareRows(base, other)
    expect(performance.now() - started).toBeLessThan(2000)
    expect(rows).toHaveLength(9 + 5000 * 9)
  })

  it('결과가 없는 쪽은 모든 값이 null이다', () => {
    const rows = loadCompareRows(null, result({ avg: 3 }))
    expect(rows.find((row) => row.group === 'overall' && row.metric === '평균(ms)')).toMatchObject({ base: null, other: 3 })
  })
})

describe('비교 가능 여부와 안내', () => {
  it('진행 중이면 안 되고, 장비 지표가 있거나 부하 측정이면 된다', () => {
    expect(comparableRun({ status: 'running', has_devices: true })).toBe(false)
    expect(comparableRun({ status: 'completed', has_devices: true, job_type: 'llm' })).toBe(true)
    expect(comparableRun({ status: 'completed', has_devices: false, job_type: 'load' })).toBe(true)
    expect(comparableRun({ status: 'completed', has_devices: false, job_type: 'llm' })).toBe(false)
    expect(comparableRun({ status: 'completed', has_devices: false, job_type: null })).toBe(false)
  })

  it('이유는 실제 이유와 맞는다', () => {
    expect(compareReason({ status: 'running', has_devices: true })).toBe('진행 중인 측정은 고를 수 없습니다.')
    expect(compareReason({ status: 'completed', has_devices: false, job_type: 'llm' })).toBe('장비 지표가 없어 비교할 수 없습니다.')
    expect(compareReason({ status: 'completed', has_devices: false, job_type: 'load' })).toBeUndefined()
  })

  it('둘 다 부하면 부하 표와 부하 그래프, 한쪽만 부하면 이유를 알린다', () => {
    const load = { has_devices: false, job_type: 'load' }
    const device = { has_devices: true, job_type: null }
    expect(compareScope(load, load)).toEqual({ loadTable: true, notice: null })
    const mixed = compareScope(load, device)
    expect(mixed.loadTable).toBe(false)
    expect(mixed.notice).toContain('한쪽만 부하 측정')
    expect(compareScope(device, device)).toEqual({ loadTable: false, notice: null })
  })

  it('한쪽만 부하면 부하 그래프 키를 빼고, 둘 다 부하면 부하 키 하나만 남긴다', () => {
    const keys = [
      { kind: 'windows', name: 'PC' },
      { kind: 'load', name: '로그인' },
      { kind: 'load', name: '결제' },
    ]
    expect(compareGraphKeys(keys, false).map((key) => key.kind)).toEqual(['windows'])
    expect(compareGraphKeys(keys, true)).toEqual([
      { kind: 'windows', name: 'PC' },
      { kind: 'load', name: '로그인' },
    ])
  })

  it('부하 대상은 측정마다 하나이고 이름으로 찾지 않는다', () => {
    const run = { targets: [{ name: '로그인 시나리오', kind: 'load' }, { name: 'PC', kind: 'windows' }] }
    expect(loadTargetName(run)).toBe('로그인 시나리오')
    expect(loadTargetName({ targets: [{ name: 'PC', kind: 'windows' }] })).toBeNull()
  })
})

describe('겹쳐 보기: 기록된 지표만 고르고, 값이 없는 구역은 숨긴다', () => {
  const measuredLoad = stats([{ name: '로그인', metrics: ['load_requests_per_sec', 'load_response_avg_ms'] }])

  it('부하 지표는 부하 대상에 기록된 것만 나온다', () => {
    expect(availableLoadMetrics(measuredLoad, '로그인')).toEqual(['load_requests_per_sec', 'load_response_avg_ms'])
    expect(availableLoadMetrics(measuredLoad, '없는 이름')).toEqual([])
    expect(availableLoadMetrics(null, '로그인')).toEqual([])
  })

  it('장비 지표는 고른 장비 가운데 누구라도 잰 것만 나온다', () => {
    const data = stats([
      { name: 'PC', metrics: ['cpu_percent'] },
      { name: '서버', metrics: ['cpu_percent', 'disk_read_bytes_per_sec'] },
      { name: '다른 장비', metrics: ['net_recv_bytes_per_sec'] },
    ])
    expect(availableDeviceMetrics(data, ['PC', '서버'])).toEqual(['cpu_percent', 'disk_read_bytes_per_sec'])
  })

  it('장비가 없으면 장비 구역과 고르기를 숨기고 제목은 부하 그래프다', () => {
    const plan = overlayPlan({ loadMetrics: ['load_requests_per_sec'], deviceMetrics: [], hasDevices: false })
    expect(plan.showDevices).toBe(false)
    expect(plan.devicePicks).toEqual([])
    expect(plan.title).toBe('부하 그래프')
  })

  it('부하 값이 하나도 없으면 부하 구역을 숨긴다(요청 결과가 없는 측정)', () => {
    const plan = overlayPlan({ loadMetrics: [], deviceMetrics: ['cpu_percent'], hasDevices: true })
    expect(plan.showLoad).toBe(false)
    expect(plan.showDevices).toBe(true)
    expect(plan.title).toBe('부하와 장비 그래프')
  })

  it('부하도 장비도 없으면 구역 자체가 없다', () => {
    const plan = overlayPlan({ loadMetrics: [], deviceMetrics: [], hasDevices: false })
    expect(plan.showLoad).toBe(false)
    expect(plan.showDevices).toBe(false)
  })

  it('지표 목록은 지시서의 것이고, 진행 중에는 95백분위를 그리지 않는다', () => {
    expect(LOAD_GRAPH_METRICS.map((item) => item.metric)).toContain('load_response_p95_ms')
    expect(LIVE_LOAD_METRICS.map((item) => item.metric)).not.toContain('load_response_p95_ms')
  })
})

describe('겹쳐 보기의 확대와 가로축', () => {
  const measured: [number, number] = [1000, 1600]

  it('측정 전체 구간과 1초 안에서 같으면 확대가 아니다', () => {
    expect(zoomOf(1000.4, 1599.6, measured)).toBeNull()
    expect(zoomOf(1000, 1600, measured)).toBeNull()
  })

  it('확대한 범위는 그대로 돌려준다. 값이 없거나 거꾸로면 확대가 아니다', () => {
    expect(zoomOf(1100, 1200, measured)).toEqual([1100, 1200])
    expect(zoomOf(null, 1200, measured)).toBeNull()
    expect(zoomOf(1200, 1100, measured)).toBeNull()
    expect(zoomOf(Number.NaN, 1200, measured)).toBeNull()
  })

  it('같은 범위인지 비교한다(같은 값을 다시 받으면 상태를 바꾸지 않는다)', () => {
    expect(sameRange([1, 2], [1, 2])).toBe(true)
    expect(sameRange([1, 2], [1, 3])).toBe(false)
    expect(sameRange(null, null)).toBe(true)
    expect(sameRange(null, [1, 2])).toBe(false)
  })

  it('두 번 눌러 되돌릴 때 측정 전체 구간이 되도록 자료 양 끝에 구간의 시작과 끝을 값 없이 붙인다', () => {
    const data = [[1100, 1200], [5, 6]] as unknown as Parameters<typeof padToRange>[0]
    const padded = padToRange(data, measured) as unknown as (number | null)[][]
    expect(padded[0]).toEqual([1000, 1100, 1200, 1600])
    expect(padded[1]).toEqual([null, 5, 6, null])
  })

  it('자료가 구간 밖에 있으면 그대로 둔다', () => {
    const data = [[500, 700], [1, 2]] as unknown as Parameters<typeof padToRange>[0]
    expect(padToRange(data, measured)).toBe(data)
  })

  it('측정의 시작과 끝으로 가로축 범위를 정한다. 끝이 시작보다 늦어야 범위가 있다', () => {
    expect(sharedRange(100, 200)).toEqual([100, 200])
    expect(sharedRange(200, 200)).toBeUndefined()
    expect(sharedRange(null, 200)).toBeUndefined()
  })

  it('부하와 장비 그래프가 같은 동기화 키를 쓴다', () => {
    expect(OVERLAY_SYNC_KEY).toBe('perfmanager-load-overlay')
  })
})

describe('빈 칸을 0으로 바꾸지 않는다', () => {
  it('이 화면의 입력은 모두 글자다. 경로가 비어 있으면 그대로 비어 있다', () => {
    const form = filled({ paths: { k6: { toolPath: '', scriptPath: '' }, jmeter: { toolPath: '', scriptPath: '' } } })
    expect(currentPathsOf(form)).toEqual({ toolPath: '', scriptPath: '' })
    expect(validateLoadForm(form)).not.toBeNull()
  })
})

function currentPathsOf(form: LoadForm) {
  return form.paths[form.tool]
}
