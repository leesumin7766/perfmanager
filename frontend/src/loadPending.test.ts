import { describe, expect, it } from 'vitest'
import { EMPTY_LOAD_FORM, applyPrefs, buildLoadBody, emptyValueNote, isPending, variableProblem, withFoundNames, type LoadForm } from './load'

const SCRIPT = { ...EMPTY_LOAD_FORM.paths.k6, scriptPath: 'D:\\s\\main.js' }

function withScript(form: LoadForm): LoadForm {
  return { ...form, paths: { ...form.paths, k6: SCRIPT }, useFile: { ...form.useFile, k6: true } }
}

describe('자동으로 넣은 변수 줄(대기)', () => {
  it('값이 비어 있으면 보내지도, 보이지도 않는다', () => {
    const form = withFoundNames(withScript(EMPTY_LOAD_FORM), ['TOKEN', 'MODE'], [])
    const body = buildLoadBody(form)
    expect(body.variables).toEqual({})
    expect(body.visible_variables).toEqual([])
  })

  it('값을 적으면 그 줄만 보내고, 가리기 설정을 따른다', () => {
    let form = withFoundNames(withScript(EMPTY_LOAD_FORM), ['TOKEN', 'MODE'], [])
    form = { ...form, variables: form.variables.map((row) => (row.name === 'MODE' ? { ...row, value: 'fast', hide: false } : row)) }
    const body = buildLoadBody(form)
    expect(body.variables).toEqual({ MODE: 'fast' })
    expect(body.visible_variables).toEqual(['MODE'])
  })

  it('대기 줄 때문에 검사 문제나 빈 값 알림이 생기지 않는다', () => {
    const form = withFoundNames(withScript(EMPTY_LOAD_FORM), ['TOKEN'], [])
    expect(variableProblem(form.variables)).toBeNull()
    expect(emptyValueNote(form.variables)).toBeNull()
  })

  it('사용자가 직접 추가한 빈 줄은 지금처럼 보낸다', () => {
    const form = { ...withScript(EMPTY_LOAD_FORM), variables: [{ id: 1, name: 'MANUAL', value: '', hide: false }], nextId: 2 }
    expect(isPending(form.variables[0])).toBe(false)
    expect(buildLoadBody(form).variables).toEqual({ MANUAL: '' })
  })

  it('저장된 조건에서 불러온 줄도 값이 없으면 대기다', () => {
    const form = applyPrefs(withScript(EMPTY_LOAD_FORM), {
      v: 2,
      tool: 'k6',
      paths: { k6: SCRIPT, jmeter: { toolPath: '', scriptPath: '' } },
      useFile: { k6: true, jmeter: false },
      simple: EMPTY_LOAD_FORM.simple,
      variables: [{ name: 'TOKEN', hide: true }],
    })
    expect(form.variables[0].auto).toBe(true)
    expect(buildLoadBody(form).variables).toEqual({})
  })
})
