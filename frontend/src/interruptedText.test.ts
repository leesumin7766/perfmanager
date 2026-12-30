// 멈춘 측정의 "까지" 글자(사이클 42).
import { describe, expect, it } from 'vitest'
import { interruptedUntilText } from './format'

describe('interruptedUntilText', () => {
  it('1분 미만은 초, 1분 넘으면 분과 초', () => {
    expect(interruptedUntilText(6)).toBe('6초까지')
    expect(interruptedUntilText(200)).toBe('3분 20초까지')
    expect(interruptedUntilText(120)).toBe('2분까지')
    expect(interruptedUntilText(-3)).toBe('0초까지')
  })
})
