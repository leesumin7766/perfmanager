// 앞 측정 마무리 기다림(사이클 42): 끝나면 시작, 취소하면 시작하지 않음, 10초가 지나면 그만둔다.
import { describe, expect, it } from 'vitest'
import { shortcutStarts, waitUntilFree } from './runWait'

function clock() {
  let now = 0
  return {
    now: () => now,
    sleep: async (ms: number) => {
      now += ms
    },
    advance: (ms: number) => {
      now += ms
    },
  }
}

describe('waitUntilFree', () => {
  it('앞 측정이 끝나면 free다', async () => {
    const time = clock()
    let calls = 0
    const outcome = await waitUntilFree(async () => ++calls < 3, { limitMs: 10_000, intervalMs: 500, cancelled: () => false, sleep: time.sleep, now: time.now })
    expect(outcome).toBe('free')
    expect(calls).toBe(3)
  })
  it('취소하면 cancelled이고 더 확인하지 않는다', async () => {
    const time = clock()
    let cancel = false
    let calls = 0
    const outcome = await waitUntilFree(async () => { calls += 1; cancel = true; return true }, {
      limitMs: 10_000, intervalMs: 500, cancelled: () => cancel, sleep: time.sleep, now: time.now,
    })
    expect(outcome).toBe('cancelled')
    expect(calls).toBe(1)
  })
  it('10초가 지나도 끝나지 않으면 timeout이다', async () => {
    const time = clock()
    const outcome = await waitUntilFree(async () => true, { limitMs: 10_000, intervalMs: 500, cancelled: () => false, sleep: time.sleep, now: time.now })
    expect(outcome).toBe('timeout')
    expect(time.now()).toBeGreaterThanOrEqual(10_000)
  })
  it('확인이 실패하면 바쁜 것으로 보고 계속 기다린다', async () => {
    const time = clock()
    let calls = 0
    const outcome = await waitUntilFree(async () => { calls += 1; if (calls < 2) throw new Error('끊김'); return false }, {
      limitMs: 10_000, intervalMs: 500, cancelled: () => false, sleep: time.sleep, now: time.now,
    })
    expect(outcome).toBe('free')
  })
})

// Ctrl+Enter 규칙(사이클 49).
describe('shortcutStarts', () => {
  const base = { key: 'Enter', ctrlOrMeta: true, isComposing: false, busy: false, waiting: false, starting: false, openDialogs: 1 }
  it('Ctrl+Enter는 시작한다', () => {
    expect(shortcutStarts(base)).toBe(true)
  })
  it('Enter만, 또는 한글 조합 중이면 시작하지 않는다', () => {
    expect(shortcutStarts({ ...base, ctrlOrMeta: false })).toBe(false)
    expect(shortcutStarts({ ...base, isComposing: true })).toBe(false)
  })
  it('시작 중, 앞 측정을 기다리는 중이면 두 번 시작하지 않는다', () => {
    expect(shortcutStarts({ ...base, busy: true })).toBe(false)
    expect(shortcutStarts({ ...base, starting: true })).toBe(false)
    expect(shortcutStarts({ ...base, waiting: true })).toBe(false)
  })
  it('안쪽 대화 상자(장비 추가, 모델 등록)가 열려 있으면 시작하지 않는다', () => {
    expect(shortcutStarts({ ...base, openDialogs: 2 })).toBe(false)
  })
})
