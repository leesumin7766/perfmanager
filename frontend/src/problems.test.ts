// 막힌 이유를 한 번에(30단계 사이클 9): 고칠 것 목록, 초점 칸, 고친 칸만 지우기.
import { describe, expect, it } from 'vitest'
import { jobProblems } from './llm'
import { clearFieldError, firstFieldOf, type FieldErrors } from './startForm'
import { EMPTY_LOAD_FORM, loadProblems, readyToolOf, validateLoadForm } from './load'
import type { LoadTools } from './api'
import { runProblems } from './runRequest'

const form = { name: '', intervalText: '0', timed: false, minutes: '0', seconds: '0' }

describe('부하 칸의 고칠 것을 모두 돌려준다', () => {
  it('주소 방식은 빠진 칸마다 한 문장씩, 확인란까지', () => {
    const problems = loadProblems({
      ...EMPTY_LOAD_FORM,
      paths: { ...EMPTY_LOAD_FORM.paths, k6: { toolPath: 'C:\\tools\\k6\\k6.exe', scriptPath: '' } },
      simple: { url: '', users: '0', seconds: '60', think: '', rest: '10', method: 'GET', bodyKind: 'json', body: '' },
    })
    expect(problems).toEqual([
      '시험할 주소를 입력하세요.',
      '접속자 수는 1부터 1000까지의 정수를 쉼표로 나눠 입력하세요.',
      '요청 사이 쉬는 시간은 0초부터 60초까지 입력하세요.',
      '부하를 줘도 되는 대상인지 확인하세요.',
    ])
  })
  it('첫 문장은 예전의 검사 결과와 같다', () => {
    expect(validateLoadForm(EMPTY_LOAD_FORM)).toBe('도구 경로(k6.exe 파일)를 입력하세요.')
  })
})

describe('LLM 칸의 고칠 것을 모두 돌려준다', () => {
  it('모델이 없고 반복 횟수도 틀리면 두 문장 모두', () => {
    const problems = jobProblems(
      { modelIds: [], prompts: ['질문'], repeat: '0', maxTokens: '', temperature: '', timeoutSec: '300', allowExternal: false, apiKeys: {} },
      [],
    )
    expect(problems).toContain('모델을 하나 이상 고르세요.')
    expect(problems.some((text) => text.startsWith('반복 횟수'))).toBe(true)
  })
})

describe('측정 시작 칸의 고칠 것을 모두 돌려준다', () => {
  it('이름, 장비, 간격이 모두 빠지면 세 문장', () => {
    expect(runProblems(form, 0, false)).toEqual(['측정 이름을 입력하세요.', '측정할 장비를 고르세요.', '측정 간격은 1초부터 60초까지 입력하세요.'])
  })
  it('시간이 틀리고 간격이 맞으면 시간 문장만', () => {
    expect(runProblems({ ...form, name: 'a', intervalText: '1', timed: true, minutes: '0', seconds: '0' }, 1, false)).toEqual([
      '측정 시간은 1초부터 24시간까지 입력하세요.',
    ])
  })
  it('시간이 간격보다 짧으면 그 문장', () => {
    expect(runProblems({ ...form, name: 'a', intervalText: '5', timed: true, minutes: '0', seconds: '3' }, 1, false)).toEqual([
      '측정 시간은 측정 간격보다 길어야 합니다.',
    ])
  })
  it('작업이 있으면 장비가 없어도 된다', () => {
    expect(runProblems({ ...form, name: 'a', intervalText: '1' }, 0, true)).toEqual([])
  })
})

describe('초점과 오류 지우기', () => {
  it('초점은 화면 순서로 가장 앞의 칸에 간다', () => {
    expect(firstFieldOf(['name', 'devices'])).toBe('devices')
    expect(firstFieldOf(['confirm', 'url'])).toBe('url')
    expect(firstFieldOf([])).toBeNull()
  })
  it('고친 칸의 오류만 지우고 나머지는 남긴다', () => {
    const errors: FieldErrors = { name: '측정 이름을 입력하세요.', interval: '측정 간격은 1초부터 60초까지 입력하세요.' }
    expect(clearFieldError(errors, 'name')).toEqual({ interval: '측정 간격은 1초부터 60초까지 입력하세요.' })
    expect(errors.name).toBeDefined() // 원래 객체는 바꾸지 않는다
  })
})

describe('처음 쓰는 사람이 고를 도구', () => {
  const tools = (k6: string | null, jmeter: string | null) =>
    ({ items: { k6: { path: k6 }, jmeter: { path: jmeter }, java: { path: null } } }) as unknown as LoadTools
  it('JMeter만 있으면 JMeter, 둘 다 있거나 없으면 k6', () => {
    expect(readyToolOf(tools(null, 'C:\\jm'))).toBe('jmeter')
    expect(readyToolOf(tools('C:\\k6.exe', 'C:\\jm'))).toBe('k6')
    expect(readyToolOf(tools(null, null))).toBe('k6')
    expect(readyToolOf(tools('C:\\k6.exe', null))).toBe('k6')
  })
})
