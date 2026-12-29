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
