import { describe, expect, it } from 'vitest'
import { stopView } from './stopState'

describe('측정 종료 화면 상태', () => {
  it('종료 중이고 실패 문구가 없으면 가져오는 중', () => {
    expect(stopView({ stopping: true, lastError: null, stopBusy: false })).toBe('fetching')
  })
  it('실패 문구가 있으면 종료 중이어도 실패 화면', () => {
    expect(stopView({ stopping: true, lastError: '장비 DB: 응답 없음', stopBusy: false })).toBe('failed')
  })
  it('다시 종료를 누른 동안에는 실패 문구가 남아 있어도 가져오는 중', () => {
    expect(stopView({ stopping: true, lastError: '장비 DB: 응답 없음', stopBusy: true })).toBe('fetching')
  })
  it('종료 요청 중이면 가져오는 중, 아무것도 아니면 보통', () => {
    expect(stopView({ stopping: false, lastError: null, stopBusy: true })).toBe('fetching')
    expect(stopView({ stopping: false, lastError: null, stopBusy: false })).toBe('idle')
  })
})
