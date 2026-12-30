// 주소 방식의 본문(사이클 30): 보내는 값, 검사, 저장하지 않는 것.
import { describe, expect, it } from 'vitest'
import { EMPTY_LOAD_FORM, buildLoadBody, loadProblems, prefsOf, type LoadForm } from './load'

const TRICKY = 'He said "hi"\nline2 `tick` ${HOME} 한글 <a>&</a> \\ end'

function simpleForm(tool: 'k6' | 'jmeter', patch: Partial<LoadForm['simple']>): LoadForm {
  return {
    ...EMPTY_LOAD_FORM,
    tool,
    paths: { ...EMPTY_LOAD_FORM.paths, [tool]: { toolPath: tool === 'k6' ? 'C:\\k6\\k6.exe' : 'C:\\jmeter', scriptPath: '' } },
    simple: { ...EMPTY_LOAD_FORM.simple, url: 'http://a.test/api', ...patch },
  }
}

describe('주소 방식의 본문', () => {
  it('POST는 본문 종류와 본문을 그대로 보낸다', () => {
    const body = buildLoadBody(simpleForm('k6', { method: 'POST', bodyKind: 'json', body: TRICKY }))
    expect(body.simple).toMatchObject({ method: 'POST', body_kind: 'json', body: TRICKY })
  })

  it('GET은 본문 항목을 보내지 않는다', () => {
    const body = buildLoadBody(simpleForm('k6', { method: 'GET' }))
    expect(body.simple).toEqual({ url: 'http://a.test/api', users: 10, duration_sec: 60, think_sec: 1, method: 'GET' })
  })

  it('다시 측정으로 불러와 본문이 비어 있으면 시작하지 않고 다시 적으라고 한다', () => {
    const problems = loadProblems(simpleForm('k6', { method: 'POST', bodyKind: 'form', body: '', bodyLost: true }))
    expect(problems).toContain('POST 본문을 다시 적으세요. 저장하지 않은 본문은 불러올 수 없습니다.')
  })

  it('JSON이 아니면 시작하지 않고, 본문은 문장에 넣지 않는다', () => {
    const secret = '{"token": "SECRET-BODY-9"'
    const problems = loadProblems(simpleForm('k6', { method: 'POST', bodyKind: 'json', body: secret }))
    expect(problems).toContain('JSON 본문이 올바르지 않습니다.')
    expect(problems.join('\n')).not.toContain('SECRET-BODY-9')
  })

  it('32KB를 넘으면 시작하지 않는다(글자 수가 아니라 바이트로 센다)', () => {
    const big = '가'.repeat(11 * 1024) // 한 글자 3바이트 → 33KB
    expect(loadProblems(simpleForm('k6', { method: 'POST', bodyKind: 'form', body: big }))).toContain(
      '본문은 32KB까지 입력할 수 있습니다.',
    )
  })

  it('JMeter 본문에 ${가 있으면 시작하지 않는다. k6에서는 괜찮다', () => {
    expect(loadProblems(simpleForm('jmeter', { method: 'POST', bodyKind: 'form', body: 'a=${HOME}' }))).toContain(
      'JMeter 본문에는 ${ 를 넣을 수 없습니다.',
    )
    expect(loadProblems(simpleForm('k6', { method: 'POST', bodyKind: 'form', body: 'a=${HOME}' }))).not.toContain(
      'JMeter 본문에는 ${ 를 넣을 수 없습니다.',
    )
  })

  it('저장하는 설정에는 본문이 들어가지 않는다', () => {
    const prefs = prefsOf(simpleForm('k6', { method: 'POST', bodyKind: 'json', body: TRICKY }))
    expect(JSON.stringify(prefs)).not.toContain('tick')
    expect(prefs.simple.body).toBe('')
    expect(prefs.simple.method).toBe('POST')
  })
})

describe('본문 문장은 상황에 맞게', () => {
  it('처음 POST를 골라 비워 둔 칸은 시작할 때만 "본문을 적으세요."', () => {
    expect(loadProblems(simpleForm('k6', { method: 'POST', bodyKind: 'json', body: '' }))).toContain('본문을 적으세요.')
  })
  it('다시 측정으로 불러와 본문이 빠진 칸만 "다시 적으세요"', () => {
    expect(loadProblems(simpleForm('k6', { method: 'POST', bodyKind: 'json', body: '', bodyLost: true }))).toContain(
      'POST 본문을 다시 적으세요. 저장하지 않은 본문은 불러올 수 없습니다.',
    )
  })
})

describe('요청 방식이 글자에 보인다', () => {
  it('GET은 주소 그대로, POST는 방식과 본문 종류를 붙인다', async () => {
    const { requestText, simpleText } = await import('./load')
    expect(requestText({ url: 'http://a.test/x', method: 'GET' })).toBe('http://a.test/x')
    expect(requestText({ url: 'http://a.test/x', method: 'POST', body_kind: 'json' })).toBe('POST http://a.test/x · JSON 본문')
    expect(requestText({ url: 'http://a.test/x', method: 'POST', body_kind: 'form' })).toBe('POST http://a.test/x · 폼 본문')
    const text = simpleText({ url: 'http://a.test/x', users: 5, duration_sec: 60, think_sec: 0, method: 'POST', body_kind: 'json', body: 'SECRET' })
    expect(text).toBe('POST http://a.test/x · JSON 본문 · 동시 접속자 5명 · 60초 · 요청 사이 0초 쉼')
    expect(text).not.toContain('SECRET')
  })
})
