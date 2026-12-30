// 끊긴 장비의 "까지" 글자(사이클 40).
import { describe, expect, it } from 'vitest'
import { shortUntilText } from './format'

describe('shortUntilText', () => {
  it('1분 미만은 초, 그 이상은 분으로 보인다', () => {
    expect(shortUntilText(2)).toBe('2초까지')
    expect(shortUntilText(120)).toBe('2분까지')
    expect(shortUntilText(0.2)).toBe('1초까지')
  })
})
