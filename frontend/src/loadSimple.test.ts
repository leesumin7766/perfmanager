import { describe, expect, it } from 'vitest'
import { applyPrefs, buildLoadBody, changeSimple, changeTool, changeToolPath, changeUseFile, EMPTY_LOAD_FORM, isSimple, prefsOf, restorePrefs, simpleText, validateLoadForm } from './load'

const URL = 'https://app.test:9000/index.do'
const READY = {
  ...changeSimple(changeToolPath(changeTool(EMPTY_LOAD_FORM, 'jmeter'), 'C:\\jm'), { url: ` ${URL} `, users: '20', think: '0.5' }),
  confirmed: true,
}

describe('주소만 넣는 시험', () => {
  it('JMeter의 처음 방식이고, k6는 항상 파일을 쓴다', () => {
    expect(isSimple(READY)).toBe(true)
    expect(isSimple(EMPTY_LOAD_FORM)).toBe(false)
  })
  it('파일 경로와 변수 없이 조건만 보낸다', () => {
    expect(validateLoadForm(READY)).toBeNull()
    expect(buildLoadBody(READY)).toEqual({
      type: 'load',
      tool: 'jmeter',
      tool_path: 'C:\\jm',
      simple: { url: URL, users: 20, duration_sec: 60, think_sec: 0.5 },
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
    expect(back.simple).toEqual({ url: URL, users: '20', seconds: '60', think: '0.5' })
    expect(back.confirmed).toBe(false)
  })
  it('전에 .jmx를 쓰던 사람은 파일 방식으로 시작한다', () => {
    const old = { v: 2, tool: 'jmeter', paths: { jmeter: { toolPath: 'C:\\jm', scriptPath: 'C:\\p.jmx' } }, variables: [] }
    expect(restorePrefs(JSON.stringify(old))?.useFile).toBe(true)
    expect(restorePrefs(JSON.stringify({ ...old, paths: {} }))?.useFile).toBe(false)
  })
  it('결과에 시험 조건을 적는다', () => {
    expect(simpleText({ url: URL, users: 20, duration_sec: 60, think_sec: 0.5 })).toBe(
      `${URL} · 동시 접속자 20명 · 60초 · 요청 사이 0.5초 쉼`,
    )
  })
})
