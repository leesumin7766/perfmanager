import { describe, expect, it } from 'vitest'
import { applyLoadPrefill, applyPrefs, buildLoadBody, changeSimple, changeTool, changeToolPath, changeUseFile, EMPTY_LOAD_FORM, isSimple, prefsOf, restorePrefs, simpleText, validateLoadForm } from './load'

const URL = 'https://app.test:9000/index.do'
const READY = {
  ...changeSimple(changeToolPath(changeTool(EMPTY_LOAD_FORM, 'jmeter'), 'C:\\jm'), { url: ` ${URL} `, users: '20', think: '0.5' }),
  confirmed: true,
}

describe('주소만 넣는 시험', () => {
  it('k6와 JMeter 모두 처음에는 주소로 시작한다', () => {
    expect(isSimple(READY)).toBe(true)
    expect(isSimple(EMPTY_LOAD_FORM)).toBe(true)
    expect(isSimple(changeUseFile(EMPTY_LOAD_FORM, true))).toBe(false)
  })
  it('k6도 주소만으로 보낸다', () => {
    const k6 = { ...changeSimple(changeToolPath(EMPTY_LOAD_FORM, 'C:\\tools\\k6\\k6.exe'), { url: URL, users: '5', think: '0' }), confirmed: true }
    expect(validateLoadForm(k6)).toBeNull()
    expect(buildLoadBody(k6)).toEqual({
      type: 'load',
      tool: 'k6',
      tool_path: 'C:\\tools\\k6\\k6.exe',
      simple: { url: URL, users: 5, duration_sec: 60, think_sec: 0, method: 'GET' },
      variables: {},
      visible_variables: [],
    })
  })
  it('방식은 도구마다 따로 기억하고, 도구를 바꿔도 남는다', () => {
    const jmeterFile = changeUseFile(changeTool(EMPTY_LOAD_FORM, 'jmeter'), true)
    const k6File = changeUseFile(EMPTY_LOAD_FORM, true)
    expect(k6File.useFile).toEqual({ k6: true, jmeter: false })
    expect(isSimple(changeTool(k6File, 'jmeter'))).toBe(true)
    expect(isSimple(changeTool(jmeterFile, 'k6'))).toBe(true)
    expect(isSimple(changeTool(jmeterFile, 'jmeter'))).toBe(false)
  })
  it('파일 경로와 변수 없이 조건만 보낸다', () => {
    expect(validateLoadForm(READY)).toBeNull()
    expect(buildLoadBody(READY)).toEqual({
      type: 'load',
      tool: 'jmeter',
      tool_path: 'C:\\jm',
      simple: { url: URL, users: 20, duration_sec: 60, think_sec: 0.5, method: 'GET' },
      variables: {},
      visible_variables: [],
    })
  })
  it('파일 방식으로 바꾸면 파일 경로가 필요하다', () => {
    const file = changeUseFile(READY, true)
    expect(file.confirmed).toBe(false)
    expect(validateLoadForm(file)).toBe('시나리오 파일 경로를 입력하세요.')
    expect(buildLoadBody(file).simple).toBeUndefined()
  })
  it('잘못된 값은 이유를 알린다', () => {
    const problem = (patch: Parameters<typeof changeSimple>[1]) => validateLoadForm({ ...changeSimple(READY, patch), confirmed: true })
    expect(problem({ url: '' })).toContain('시험할 주소')
    expect(problem({ url: 'app.test' })).toContain('http://')
    expect(problem({ users: '0' })).toContain('접속자')
    expect(problem({ users: '1.5' })).toContain('접속자')
    expect(problem({ seconds: '' })).toContain('시험 시간')
    expect(problem({ think: '' })).toContain('쉬는 시간')
    expect(problem({ think: '61' })).toContain('쉬는 시간')
  })
  it('주소가 바뀌면 확인란을 풀고, 접속자 수만 바뀌면 그대로 둔다', () => {
    expect(changeSimple(READY, { url: 'http://other.test' }).confirmed).toBe(false)
    expect(changeSimple(READY, { users: '5' }).confirmed).toBe(true)
  })
  it('다음에 다시 쓰도록 기억한다', () => {
    const back = applyPrefs(EMPTY_LOAD_FORM, restorePrefs(JSON.stringify(prefsOf(READY))))
    expect(back.simple).toEqual({ url: URL, users: '20', seconds: '60', think: '0.5', rest: '10', method: 'GET', bodyKind: 'json', body: '' })
    expect(back.confirmed).toBe(false)
  })
  it('전에 .jmx를 쓰던 사람은 파일 방식으로 시작한다', () => {
    const old = { v: 2, tool: 'jmeter', paths: { jmeter: { toolPath: 'C:\\jm', scriptPath: 'C:\\p.jmx' } }, variables: [] }
    expect(restorePrefs(JSON.stringify(old))?.useFile).toEqual({ k6: false, jmeter: true })
    expect(restorePrefs(JSON.stringify({ ...old, paths: {} }))?.useFile).toEqual({ k6: false, jmeter: false })
  })
  it('전에 k6 시나리오 경로를 저장한 사람은 파일 방식으로 시작한다', () => {
    const old = { v: 2, tool: 'k6', paths: { k6: { toolPath: 'C:\\tools\\k6\\k6.exe', scriptPath: 'C:\\main.js' } }, variables: [] }
    expect(restorePrefs(JSON.stringify(old))?.useFile).toEqual({ k6: true, jmeter: false })
  })
  it('결과에 시험 조건을 적는다', () => {
    expect(simpleText({ url: URL, users: 20, duration_sec: 60, think_sec: 0.5 })).toBe(
      `${URL} · 동시 접속자 20명 · 60초 · 요청 사이 0.5초 쉼`,
    )
  })
})

describe('주소로 연 새 측정 칸: 경로와 변수는 그대로 둔다', () => {
  const variables = [{ id: 1, name: 'token', value: 'x', hide: true }] as unknown as typeof EMPTY_LOAD_FORM.variables
  const current = {
    ...EMPTY_LOAD_FORM,
    tool: 'k6' as const,
    paths: { k6: { toolPath: 'C:\\k6.exe', scriptPath: 'C:\\s.js' }, jmeter: { toolPath: 'C:\\jm', scriptPath: 'C:\\p.jmx' } },
    useFile: { k6: true, jmeter: true },
    variables,
    nextId: 2,
    targetName: '내 대상',
    confirmed: true,
    simple: { ...EMPTY_LOAD_FORM.simple, url: 'https://old.test/', users: '4', seconds: '7', body: 'secret-body' },
  }

  it('경로, 다른 도구의 방식, 변수, 도구, 대상 이름은 지금 값을 그대로 둔다', () => {
    const next = applyLoadPrefill(current, { url: 'https://new.test/a', users: [3], seconds: 5 })
    expect(next.paths).toBe(current.paths)
    expect(next.variables).toBe(current.variables)
    expect(next.tool).toBe('k6')
    expect(next.nextId).toBe(2)
    expect(next.targetName).toBe('내 대상')
    expect(next.useFile.jmeter).toBe(true)
  })

  it('현재 도구의 주소 방식을 고르고, 확인란은 푼다', () => {
    const next = applyLoadPrefill(current, { url: 'https://new.test/a' })
    expect(next.useFile.k6).toBe(false)
    expect(next.confirmed).toBe(false)
  })

  it('주소, 접속자 수, 시험 시간을 채운다. 여러 접속자 수는 쉼표로 적는다', () => {
    const next = applyLoadPrefill(current, { url: 'https://new.test/a', users: [5, 10, 20], seconds: 90 })
    expect(next.simple.url).toBe('https://new.test/a')
    expect(next.simple.users).toBe('5, 10, 20')
    expect(next.simple.seconds).toBe('90')
  })

  it('주소에 없는 값은 기본값, 틀린 값(null)은 빈 칸이다', () => {
    const missing = applyLoadPrefill(current, { url: 'https://new.test/a' })
    expect(missing.simple.users).toBe(EMPTY_LOAD_FORM.simple.users)
    expect(missing.simple.seconds).toBe(EMPTY_LOAD_FORM.simple.seconds)
    const wrong = applyLoadPrefill(current, { url: null, users: null, seconds: null })
    expect(wrong.simple.url).toBe('')
    expect(wrong.simple.users).toBe('')
    expect(wrong.simple.seconds).toBe('')
    expect(wrong.paths).toBe(current.paths)
  })
})
