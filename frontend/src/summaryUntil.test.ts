// 요약 칸의 "최대 … · N초까지"(사이클 42): 끊긴 장비는 최대 옆에 까지 시각을 붙인다.
import { describe, expect, it } from 'vitest'
import { deviceSummaryItems } from './ui'

const metrics = {
  cpu_percent: { avg: 5.1, max: 10, p95: 9, count: 6 },
}

describe('deviceSummaryItems 까지 표시', () => {
  it('끊긴 장비는 최대 옆에 까지를 붙이고, 끝까지 있으면 붙이지 않는다', () => {
    const items = deviceSummaryItems([
      { name: '이 PC', metrics, short_until_sec: 6 },
      { name: 'DB', metrics, short_until_sec: null },
    ])
    expect(items[0].sub).toBe('최대 10.0% · 6초까지')
    expect(items[1].sub).toBe('최대 10.0%')
  })
})
