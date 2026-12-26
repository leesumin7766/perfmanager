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
  })
  it('다시 읽으면 같은 경로', () => {
    const href = routeHref({ name: 'project', id: 7 })
    expect(parseRoute(href)).toEqual({ name: 'project', id: 7 })
  })
})
