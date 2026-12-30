import { describe, expect, it } from 'vitest'
import { EMPTY_LOAD_FORM, RECENT_SCENARIO_LIMIT, readRecentScenarios, rememberScenario, withFoundNames } from './load'

describe('최근 시나리오', () => {
  it('최근 경로가 맨 앞에 오고 같은 경로는 한 번만 남는다', () => {
    let list = readRecentScenarios(null)
    list = rememberScenario(list, 'k6', 'D:\\a\\main.js')
    list = rememberScenario(list, 'k6', 'D:\\b\\main.js')
    list = rememberScenario(list, 'k6', ' "D:\\a\\main.js" ')
    expect(list.k6).toEqual(['D:\\a\\main.js', 'D:\\b\\main.js'])
    expect(list.jmeter).toEqual([])
  })

  it('도구마다 다섯 개까지만 남긴다', () => {
    let list = readRecentScenarios(null)
    for (let index = 0; index < RECENT_SCENARIO_LIMIT + 3; index += 1) {
      list = rememberScenario(list, 'jmeter', `D:\\p${index}.jmx`)
    }
    expect(list.jmeter).toHaveLength(RECENT_SCENARIO_LIMIT)
    expect(list.jmeter[0]).toBe(`D:\\p${RECENT_SCENARIO_LIMIT + 2}.jmx`)
  })

  it('깨진 저장값은 빈 목록으로 읽는다', () => {
    expect(readRecentScenarios('{not json')).toEqual({ k6: [], jmeter: [] })
    expect(readRecentScenarios('[1,2]')).toEqual({ k6: [], jmeter: [] })
    expect(readRecentScenarios('{"k6":[1,"D:\\\\x.js",""]}')).toEqual({ k6: ['D:\\x.js'], jmeter: [] })
  })
})

describe('찾은 변수 이름', () => {
  it('아직 없는 이름만 빈 값에 가리기를 켠 채 넣는다', () => {
    const form = { ...EMPTY_LOAD_FORM, variables: [{ id: 1, name: 'HOST', value: 'x', hide: false }], nextId: 2 }
    const next = withFoundNames(form, ['HOST', 'TOKEN'], [])
    expect(next.variables.map((variable) => variable.name)).toEqual(['HOST', 'TOKEN'])
    expect(next.variables[1]).toEqual({ id: 2, name: 'TOKEN', value: '', hide: true, auto: true })
    expect(next.nextId).toBe(3)
  })

  it('사용자가 지운 이름은 다시 넣지 않고, 넣을 것이 없으면 같은 양식을 돌려준다', () => {
    const form = EMPTY_LOAD_FORM
    const next = withFoundNames(form, ['TOKEN'], ['TOKEN'])
    expect(next).toBe(form)
  })
})
