import { describe, expect, it } from 'vitest'
import { changedConnectionIds, shouldApplyQuiet } from './refresh'

describe('조용한 다시 읽기', () => {
  it('지금 화면과 같으면 다시 그리지 않는다', () => {
    expect(shouldApplyQuiet([{ id: 1 }], [{ id: 1 }], 3, 3)).toBe(false)
  })
  it('지금 화면과 다르면 적용한다', () => {
    expect(shouldApplyQuiet([{ id: 1 }], [{ id: 1 }, { id: 2 }], 3, 3)).toBe(true)
  })
  it('다른 창에서 지운 장비를 지금 화면에서 뺀다. 처음 값과 같아도 화면과 비교하므로 적용한다', () => {
    // 화면: 처음 장비 1과 내가 추가한 장비 2. 다른 창에서 장비 2를 지웠다. 읽은 값은 처음 값(장비 1)과 같다.
    const screen = [{ id: 1 }, { id: 2 }]
    const read = [{ id: 1 }]
    expect(shouldApplyQuiet(screen, read, 5, 5)).toBe(true)
  })
  it('읽는 동안 사용자가 바꿨으면(version이 달라졌으면) 버린다', () => {
    expect(shouldApplyQuiet([{ id: 1 }], [{ id: 2 }], 5, 6)).toBe(false)
  })
})

describe('접속 정보가 바뀐 장비', () => {
  const before = [
    { id: 1, host: 'a', port: 22, username: 'u', key_path: null },
    { id: 2, host: 'b', port: 22, username: 'u', key_path: null },
  ]
  it('바뀐 장비만', () => {
    expect(changedConnectionIds(before, [{ ...before[0], username: 'v' }, before[1]])).toEqual([1])
  })
  it('새 장비와 사라진 장비는 아니다', () => {
    expect(changedConnectionIds(before, [before[0], { id: 9, host: 'z', port: 22, username: 'u', key_path: null }])).toEqual([])
  })
})
