// 초 표시(peer 38 검수): 0.1초보다 짧으면 ms, 정확히 0이면 0초, 차이에도 같은 단위.
import { describe, expect, it } from 'vitest'
import { formatDiff, formatSeconds } from './format'

describe('formatSeconds', () => {
  it('0.1초보다 짧으면 ms로 보인다', () => {
    expect(formatSeconds(0.0014)).toBe('1.4ms')
    expect(formatSeconds(0.0093)).toBe('9.3ms')
    expect(formatSeconds(0.045)).toBe('45ms')
  })
  it('정확히 0은 0초, 그 밖은 예전 자리수다', () => {
    expect(formatSeconds(0)).toBe('0초')
    expect(formatSeconds(0.1)).toBe('0.10초')
    expect(formatSeconds(2.5)).toBe('2.50초')
    expect(formatSeconds(12.345)).toBe('12.3초')
    expect(formatSeconds(null)).toBe('-')
  })
  it('LLM 시간 차이도 같은 단위를 쓴다', () => {
    expect(formatDiff('llm_total_sec', 0.0014)).toBe('+1.4ms')
    expect(formatDiff('llm_total_sec', -2.5)).toBe('-2.50초')
    expect(formatDiff('llm_total_sec', 0)).toBe('0초')
  })
})
