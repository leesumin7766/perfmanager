import { describe, expect, it } from 'vitest'
import type { Device, RunTarget } from './api'
import { buildRunBody, defaultRunName, passwordDevices, passwordsToSend } from './runRequest'
import { measuredTargets, missingCell, notStartedLabel, targetStateLabel } from './runTargets'

function target(partial: Partial<RunTarget> & Pick<RunTarget, 'name'>): RunTarget {
  return {
    device_id: null,
    kind: 'linux',
    status: 'completed',
    error: null,
    log_file: null,
    missing_metrics: [],
    clock_offset_sec: null,
    start_result: null,
    ...partial,
  }
}

function device(partial: Partial<Device> & Pick<Device, 'id' | 'kind'>): Device {
  return {
    project_id: 1,
    name: `장비 ${partial.id}`,
    host: null,
    port: null,
    username: null,
    key_path: null,
    mem_total_bytes: null,
    created_at: '2026-12-28 10:00:00',
    is_vm: false,
    map_x: null,
    map_y: null,
    ...partial,
  }
}

const FORM = { name: '  시험 측정 ', intervalText: '1', timed: false, minutes: '0', seconds: '0' }
const KEYED = device({ id: 2, kind: 'linux', host: 'h', username: 'u', key_path: '/k' })
const PASSWORD = device({ id: 3, kind: 'linux', host: 'h', username: 'u', key_path: null })
const NEW_DEVICE = device({ id: 4, kind: 'linux', key_path: null })
const WINDOWS = device({ id: 1, kind: 'windows' })

describe('시작하지 못한 대상의 표시', () => {
  it('이유에 따라 연결 안 됨 또는 시작하지 못함으로 쓴다', () => {
    expect(notStartedLabel(target({ name: 'a', start_result: 'not_connected' }))).toBe('연결 안 됨')
    expect(notStartedLabel(target({ name: 'a', start_result: 'start_failed' }))).toBe('시작하지 못함')
    expect(notStartedLabel(target({ name: 'a' }))).toBeNull()
  })

  it('상태 칸은 실패 대신 이유를 쓴다', () => {
    expect(targetStateLabel(target({ name: 'a', status: 'failed', start_result: 'not_connected' }))).toBe('연결 안 됨')
    expect(targetStateLabel(target({ name: 'a', status: 'failed' }))).toBe('실패')
  })

  it('그래프와 통계에는 시작한 대상만 넣는다', () => {
    const list = [target({ name: 'a' }), target({ name: 'b', start_result: 'not_connected', status: 'failed' })]
    expect(measuredTargets(list).map((item) => item.name)).toEqual(['a'])
  })

  it('측정하지 못한 항목 칸은 시작하지 못한 대상이면 -, 시작한 대상이 빈 목록이면 없음', () => {
    expect(missingCell(target({ name: 'b', start_result: 'start_failed' }), ['CPU'])).toBe('-')
    expect(missingCell(target({ name: 'a' }), [])).toBe('없음')
    expect(missingCell(target({ name: 'a' }), ['CPU', '메모리'])).toBe('CPU, 메모리')
  })
})

describe('측정 시작 요청', () => {
  it('접속 정보가 없는 장비는 비밀번호를 묻지도 보내지도 않는다', () => {
    expect(passwordDevices([NEW_DEVICE, PASSWORD, KEYED, WINDOWS]).map((item) => item.id)).toEqual([3])
    expect(passwordsToSend([NEW_DEVICE], { 4: 'pw' })).toEqual({})
  })

  it('비워 둔 비밀번호는 보내지 않는다(연결하지 않고 측정한다)', () => {
    expect(passwordsToSend([PASSWORD], { 3: '' })).toEqual({})
    expect(passwordsToSend([PASSWORD], { 3: 'pw' })).toEqual({ '3': 'pw' })
  })

  it('연결되지 않은 장비가 섞여 있어도 요청을 막지 않는다', () => {
    const built = buildRunBody(FORM, [WINDOWS, NEW_DEVICE], {})
    expect(built.ok).toBe(true)
    if (built.ok) {
      expect(built.body.name).toBe('시험 측정')
      expect(built.body.device_ids).toEqual([1, 4])
      expect(built.body.interval_sec).toBe(1)
      expect(built.body.passwords).toBeUndefined()
    }
  })

  it('고른 장비가 없으면 측정할 장비를 고르라고 알린다. 작업이 있으면 장비가 없어도 된다', () => {
    expect(buildRunBody(FORM, [], {})).toEqual({ ok: false, error: '측정할 장비를 고르세요.' })
    const job = { type: 'llm' as const, model_ids: [1], prompts: ['안녕'], repeat: 1, timeout_sec: 300, allow_external: false, api_keys: {} }
    expect(buildRunBody(FORM, [], {}, job).ok).toBe(true)
  })

  it('측정 이름이 비면 막는다', () => {
    expect(buildRunBody({ ...FORM, name: '  ' }, [WINDOWS], {})).toEqual({ ok: false, error: '측정 이름을 입력하세요.' })
  })

  it('기본 측정 이름은 연 때의 시각으로 쓴다', () => {
    expect(defaultRunName(new Date(2026, 11, 28, 9, 5))).toBe('2026-12-28 09:05 측정')
  })
})
