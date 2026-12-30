// 고른 장비의 계산(사이클 2, 3): 이 PC만 있는 프로젝트, 설정 안 된 Linux만 있는 프로젝트, 둘 다 있는 프로젝트.
import { describe, expect, it } from 'vitest'
import type { Device } from './api'
import { chosenIdsOf, onlyPcOrNone, pcPendingOf, startCountOf, touchedAfterChange } from './chosen'

function device(id: number, kind: Device['kind'], extra: Partial<Device> = {}): Device {
  return {
    id,
    project_id: 1,
    name: `장비${id}`,
    kind,
    host: null,
    port: null,
    username: null,
    key_path: null,
    mem_total_bytes: null,
    created_at: '2026-12-30 10:00:00',
    is_vm: false,
    map_x: null,
    map_y: null,
    ...extra,
  }
}

const PC = device(1, 'windows')
const SET_UP = device(2, 'linux', { host: '10.0.0.5', username: 'me', key_path: '/keys/a' })
const UNSET = device(3, 'linux')

describe('이 PC만 있는 프로젝트', () => {
  it('이 PC는 고른 채로 있고, 등록되어 있으니 대기 상태가 아니다', () => {
    expect(chosenIdsOf([PC], {})).toEqual([1])
    expect(pcPendingOf([PC])).toBe(false)
    expect(onlyPcOrNone([PC])).toBe(true)
    expect(startCountOf([1], false, true)).toBe(1)
  })
})

describe('설정 안 된 Linux만 있는 프로젝트', () => {
  it('설정 안 된 장비는 처음에 고르지 않는다', () => {
    expect(chosenIdsOf([UNSET], {})).toEqual([])
  })
  it('이 PC는 아직 등록되지 않았으니 고른 채로 한 대로 센다', () => {
    expect(pcPendingOf([UNSET])).toBe(true)
    expect(onlyPcOrNone([UNSET])).toBe(false)
    expect(startCountOf([], true, true)).toBe(1)
    expect(startCountOf([], true, false)).toBe(0) // 이 PC를 뺐으면 세지 않는다
  })
  it('사용자가 고르면 그 뒤로 그 값을 따른다', () => {
    const touched = touchedAfterChange([UNSET], [], [3], {})
    expect(chosenIdsOf([UNSET], touched)).toEqual([3])
  })
  it('설정을 마치면 골라진 것이 된다(사용자가 손대지 않은 장비)', () => {
    expect(chosenIdsOf([SET_UP], {})).toEqual([2])
  })
})

describe('이 PC와 설정 안 된 Linux가 함께 있는 프로젝트', () => {
  it('이 PC만 고르고 설정 안 된 장비는 뺀다', () => {
    expect(chosenIdsOf([PC, UNSET], {})).toEqual([1])
  })
  it('설정된 장비와 함께 고르면 둘 다 센다', () => {
    expect(startCountOf(chosenIdsOf([PC, SET_UP, UNSET], {}), false, true)).toBe(2)
  })
})

describe('사용자의 선택은 설정을 마친 뒤에도 바뀌지 않는다', () => {
  it('뺀 장비는 설정을 마친 뒤에도 빠져 있다', () => {
    const touched = touchedAfterChange([SET_UP], [2], [], {})
    expect(chosenIdsOf([SET_UP], touched)).toEqual([])
  })
  it('고른 장비는 설정이 바뀌어도 고른 채로 있다', () => {
    const cleared = device(3, 'linux', { host: null, username: null })
    const touched = touchedAfterChange([UNSET], [], [3], {})
    expect(chosenIdsOf([cleared], touched)).toEqual([3])
  })
  it('바뀐 장비만 기억한다', () => {
    const touched = touchedAfterChange([PC, SET_UP, UNSET], [1, 2], [1, 3], {})
    expect(touched).toEqual({ 2: false, 3: true })
  })
})

describe('장비 탭으로 가는 단추', () => {
  it('장비가 없거나 이 PC뿐일 때 보인다', () => {
    expect(onlyPcOrNone([])).toBe(true)
    expect(onlyPcOrNone([PC])).toBe(true)
    expect(onlyPcOrNone([PC, SET_UP])).toBe(false)
  })
})
