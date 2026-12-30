import { describe, expect, it } from 'vitest'
import { parseRoute, routeHref } from './route'

describe('주소 해석', () => {
  it('처음 화면', () => {
    expect(parseRoute('#/')).toEqual({ name: 'home' })
    expect(parseRoute('')).toEqual({ name: 'home' })
  })
  it('프로젝트와 측정', () => {
    expect(parseRoute('#/projects/3')).toEqual({ name: 'project', id: 3 })
    expect(parseRoute('#/runs/12')).toEqual({ name: 'run', id: 12 })
  })
  it('비교: 기준과 비교 번호', () => {
    expect(parseRoute('#/projects/2/compare?base=1&other=5')).toEqual({
      name: 'compare', id: 2, base: 1, other: 5,
    })
  })
  it('비교: 잘못된 번호는 빈 값', () => {
    expect(parseRoute('#/projects/2/compare?base=x')).toEqual({
      name: 'compare', id: 2, base: null, other: null,
    })
  })
  it('없는 주소와 잘못된 번호', () => {
    expect(parseRoute('#/nope')).toEqual({ name: 'notFound' })
    expect(parseRoute('#/projects/0')).toEqual({ name: 'notFound' })
    expect(parseRoute('#/projects/abc')).toEqual({ name: 'notFound' })
    expect(parseRoute('#/projects/2/extra')).toEqual({ name: 'notFound' })
  })
})

describe('주소 만들기', () => {
  it('비교 주소는 빈 번호를 뺀다', () => {
    expect(routeHref({ name: 'compare', id: 2, base: 1, other: null })).toBe('#/projects/2/compare?base=1')
    const graphs = '#/projects/2/compare?base=1&other=5&view=graphs'
    expect(routeHref({ name: 'compare', id: 2, base: 1, other: 5, view: 'graphs' })).toBe(graphs)
    expect(parseRoute(graphs)).toEqual({ name: 'compare', id: 2, base: 1, other: 5, view: 'graphs' })
    expect(parseRoute('#/projects/2/compare?base=1&other=5&view=x')).toEqual({ name: 'compare', id: 2, base: 1, other: 5 })
  })
  it('다시 읽으면 같은 경로', () => {
    const href = routeHref({ name: 'project', id: 7 })
    expect(parseRoute(href)).toEqual({ name: 'project', id: 7 })
  })
})

describe('프로젝트 탭: 주소에 남고, 없거나 잘못되면 측정 탭', () => {
  it('탭이 있으면 그 탭을 읽는다', () => {
    expect(parseRoute('#/projects/1?tab=devices')).toEqual({ name: 'project', id: 1, tab: 'devices' })
    expect(parseRoute('#/projects/1?tab=llm')).toEqual({ name: 'project', id: 1, tab: 'llm' })
  })
  it('잘못된 탭 값은 무시한다(측정 탭과 같다)', () => {
    expect(parseRoute('#/projects/1?tab=nope')).toEqual({ name: 'project', id: 1 })
  })
  it('탭은 주소의 tab으로 연다. 맵이 기본이고, 측정 탭은 ?tab=runs다', () => {
    expect(routeHref({ name: 'project', id: 1, tab: 'runs' })).toBe('#/projects/1?tab=runs')
    expect(routeHref({ name: 'project', id: 1 })).toBe('#/projects/1')
    expect(routeHref({ name: 'project', id: 1, tab: 'map' })).toBe('#/projects/1?tab=map')
    expect(parseRoute('#/projects/1?tab=runs')).toEqual({ name: 'project', id: 1, tab: 'runs' })
    expect(parseRoute('#/projects/1?tab=map')).toEqual({ name: 'project', id: 1, tab: 'map' })
    expect(routeHref({ name: 'project', id: 1, tab: 'devices' })).toBe('#/projects/1?tab=devices')
    expect(parseRoute(routeHref({ name: 'project', id: 4, tab: 'llm' }))).toEqual({ name: 'project', id: 4, tab: 'llm' })
  })
})

describe('없앤 화면의 주소', () => {
  it('#/ai는 없는 주소다(19단계에서 뺐다)', () => {
    expect(parseRoute('#/ai')).toEqual({ name: 'notFound' })
  })
})

// 주소로 채우기(사이클 48): 맞는 값만 넣고, 틀린 값과 받지 않는 값은 버린다.
function prefillOf(hash: string): unknown {
  return (parseRoute(hash) as { prefill?: unknown }).prefill
}

describe('주소로 채우는 새 측정 칸', () => {
  it('맞는 값은 넣는다. kind는 device, load, llm', () => {
    expect(parseRoute('#/projects/3?new=1&kind=load&url=https://a.test/x&users=20&seconds=60')).toMatchObject({
      name: 'project',
      id: 3,
      prefill: { kind: 'load', url: 'https://a.test/x', users: [20], seconds: 60 },
    })
    expect(parseRoute('#/projects/3?new=1&kind=device')).toMatchObject({ prefill: { kind: 'none' } })
    expect(parseRoute('#/projects/3?new=1&kind=llm')).toMatchObject({ prefill: { kind: 'llm' } })
  })
  it('new가 없으면 채우지 않는다', () => {
    expect(parseRoute('#/projects/3?kind=load&url=https://a.test')).not.toHaveProperty('prefill')
  })
  it('틀린 값은 null로 온다(칸을 비운다). 숫자가 아님, 범위 밖, http/https가 아닌 주소, 공백이 있는 주소', () => {
    const prefill = prefillOf('#/projects/3?new=1&kind=load&url=ftp://a.test&users=abc&seconds=86401')
    expect(prefill).toEqual({ kind: 'load', url: null, users: null, seconds: null })
    expect(prefillOf('#/projects/3?new=1&kind=load&users=0')).toEqual({ kind: 'load', users: null })
    expect(prefillOf('#/projects/3?new=1&kind=load&users=1001')).toEqual({ kind: 'load', users: null })
    expect(prefillOf('#/projects/3?new=1&kind=load&url=https%3A%2F%2Fa.test%2Fa%20b')).toEqual({ kind: 'load', url: null })
  })
  it('없는 값은 키를 넣지 않는다(칸의 기본값을 쓴다)', () => {
    expect(prefillOf('#/projects/3?new=1&kind=load&users=5')).toEqual({ kind: 'load', users: [5] })
    expect(prefillOf('#/projects/3?new=1&kind=load')).toEqual({ kind: 'load' })
  })
  it('접속자 수 칸과 같은 규칙으로 여러 값을 받는다', () => {
    expect(prefillOf('#/projects/3?new=1&kind=load&users=5,10,20')).toEqual({ kind: 'load', users: [5, 10, 20] })
    expect(prefillOf('#/projects/3?new=1&kind=load&users=5,5')).toEqual({ kind: 'load', users: null })
    expect(prefillOf('#/projects/3?new=1&kind=load&users=1,2,3,4,5,6,7,8,9,10,11')).toEqual({ kind: 'load', users: null })
  })
  it('사용자 이름과 비밀번호가 든 주소는 받지 않는다', () => {
    const prefill = prefillOf('#/projects/3?new=1&kind=load&url=http%3A%2F%2Fuser%3Asecret-pw%40a.test')
    expect(prefill).toEqual({ kind: 'load', url: null })
    expect(JSON.stringify(prefill)).not.toContain('secret-pw')
  })
  it('비밀번호, 키 경로, 도구 경로, 시나리오 경로는 읽지 않는다', () => {
    const route = parseRoute('#/projects/3?new=1&kind=load&password=secret-pw&key_path=C:%2Fkey&tool_path=C:%2Fk6.exe&script=C:%2Fs.js')
    expect(JSON.stringify(route)).not.toMatch(/secret-pw|key_path|C:\/key|k6\.exe|s\.js/)
  })
  it('알 수 없는 kind는 시작 칸을 장비만으로 연다', () => {
    expect(prefillOf('#/projects/3?new=1&kind=weird')).toEqual({ kind: 'none' })
  })

  it('주소 안의 "?"는 값의 일부다. 첫 "?"에서만 나눈다', () => {
    expect(prefillOf('#/projects/3?new=1&kind=load&url=http%3A%2F%2F127.0.0.1%3A18950%2Ffast%3Fa%3D1&users=4')).toEqual({
      kind: 'load',
      url: 'http://127.0.0.1:18950/fast?a=1',
      users: [4],
    })
    expect(prefillOf('#/projects/3?new=1&kind=load&url=http://127.0.0.1:18950/fast?a=1&users=4')).toEqual({
      kind: 'load',
      url: 'http://127.0.0.1:18950/fast?a=1',
      users: [4],
    })
  })

  it('모르는 이름이 있으면 주소가 잘렸을 수 있으므로 주소는 넣지 않는다', () => {
    expect(prefillOf('#/projects/3?new=1&kind=load&url=http://a.test/x?a=1&b=2&users=4')).toEqual({ kind: 'load', url: null, users: [4] })
  })

  it('kind=device와 seconds를 함께 주면 시간 지정으로 연다', () => {
    expect(prefillOf('#/projects/3?new=1&kind=device&seconds=5')).toEqual({ kind: 'none', seconds: 5 })
  })
})
