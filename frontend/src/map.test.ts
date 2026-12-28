import { describe, expect, it } from 'vitest'
import type { Device } from './api'
import {
  CHECK_PARALLEL,
  SPOT_GAP_PX,
  STALE_MS,
  clampPixel,
  clampRatioFor,
  checkAllMessage,
  effectivePosition,
  prunePending,
  visibleNotice,
  edgePoint,
  finishCheck,
  freeSpot,
  isDragStart,
  linkStyle,
  lineEnds,
  mapKindOf,
  nextChecks,
  nextName,
  nudgeRatio,
  popupPlacement,
  resetCheck,
  startCheck,
  statusOf,
  summaryText,
  usesPassword,
  wantsAutoCheck,
  wantsCheck,
  type CheckStates,
} from './map'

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

const NOW = Date.parse('2026-12-28T10:00:00')
const KEYED = device({ id: 2, kind: 'linux', host: '192.0.2.10', username: 'tester', key_path: '/k/id' })
const PASSWORD = device({ id: 3, kind: 'linux', host: '192.0.2.11', username: 'tester', key_path: null })
const EMPTY = device({ id: 4, kind: 'linux' })
const WINDOWS = device({ id: 1, kind: 'windows' })

describe('장비 종류와 상태', () => {
  it('종류는 Windows, Linux, VM으로 나뉜다', () => {
    expect(mapKindOf(WINDOWS)).toBe('windows')
    expect(mapKindOf(KEYED)).toBe('linux')
    expect(mapKindOf({ ...KEYED, is_vm: true })).toBe('vm')
  })

  it('접속 정보가 없으면 설정 필요, 비밀번호 장비는 확인 전이다', () => {
    expect(statusOf(EMPTY, undefined, NOW)).toBe('needs_setup')
    expect(statusOf(PASSWORD, undefined, NOW)).toBe('unchecked')
    expect(usesPassword(PASSWORD)).toBe(true)
    expect(usesPassword(KEYED)).toBe(false)
  })

  it('확인 중이면 확인하는 중, 결과가 있으면 연결됨이나 연결 안 됨이다', () => {
    const checking = startCheck({}, KEYED.id).states[KEYED.id]
    expect(statusOf(KEYED, checking, NOW)).toBe('checking')
    const ok = finishCheck({ [KEYED.id]: checking }, KEYED.id, checking.seq, { ok: true, at: NOW })
    expect(statusOf(KEYED, ok[KEYED.id], NOW)).toBe('connected')
    const bad = finishCheck({ [KEYED.id]: checking }, KEYED.id, checking.seq, { ok: false, at: NOW, reason: 'x' })
    expect(statusOf(KEYED, bad[KEYED.id], NOW)).toBe('not_connected')
  })

  it('내 PC(Windows)는 따로 확인하지 않아서 연결됨이다', () => {
    expect(statusOf(WINDOWS, undefined, NOW)).toBe('connected')
  })

  it('마지막 확인에서 5분이 지나면 지금 상태처럼 보이지 않고 확인 전이 된다', () => {
    const state = { seq: 1, checking: false, outcome: { ok: true, at: NOW } }
    expect(statusOf(KEYED, state, NOW + STALE_MS - 1)).toBe('connected')
    expect(statusOf(KEYED, state, NOW + STALE_MS)).toBe('unchecked')
  })

  it('키 장비는 오래된 결과를 자동으로 다시 확인하고, 비밀번호 장비는 자동으로 확인하지 않는다', () => {
    const old = { seq: 1, checking: false, outcome: { ok: true, at: NOW } }
    expect(wantsAutoCheck(KEYED, undefined, NOW)).toBe(true)
    expect(wantsAutoCheck(KEYED, old, NOW + STALE_MS)).toBe(true)
    expect(wantsAutoCheck(KEYED, old, NOW + 1000)).toBe(false)
    expect(wantsAutoCheck(PASSWORD, undefined, NOW)).toBe(false)
    expect(wantsAutoCheck(EMPTY, undefined, NOW)).toBe(false)
    expect(wantsAutoCheck(WINDOWS, undefined, NOW)).toBe(false)
  })

  it('동시에 확인하는 장비는 최대 4대이고, 확인이 끝나면 다음 장비를 잇는다', () => {
    const many = Array.from({ length: 9 }, (_, index) =>
      device({ id: 100 + index, kind: 'linux', host: 'h', username: 'u', key_path: '/k' }),
    )
    expect(CHECK_PARALLEL).toBe(4)
    expect(nextChecks(many, {}, NOW, null)).toHaveLength(4)
    const busy: CheckStates = Object.fromEntries(
      many.slice(0, 3).map((d) => [d.id, { seq: 1, checking: true, outcome: null }]),
    )
    expect(nextChecks(many, busy, NOW, null)).toHaveLength(1)
    const full: CheckStates = Object.fromEntries(
      many.slice(0, 4).map((d) => [d.id, { seq: 1, checking: true, outcome: null }]),
    )
    expect(nextChecks(many, full, NOW, null)).toHaveLength(0)
  })

  it('"모두 연결 확인"은 고른 시각 뒤에 결과가 없는 키 장비를 확인 대상으로 넣는다', () => {
    const forced = NOW + 1000
    expect(wantsCheck(KEYED, undefined, NOW, forced)).toBe(true)
    expect(wantsCheck(KEYED, { seq: 1, checking: false, outcome: { ok: true, at: forced + 1 } }, NOW, forced)).toBe(false)
    expect(wantsCheck(PASSWORD, undefined, NOW, forced)).toBe(false)
    expect(wantsCheck(EMPTY, undefined, NOW, forced)).toBe(false)
  })
})

describe('늦게 온 결과와 정보 변경', () => {
  it('새 확인이 시작되면 이전 확인의 늦은 결과는 무시한다', () => {
    const first = startCheck({}, KEYED.id)
    const second = startCheck(first.states, KEYED.id)
    const late = finishCheck(second.states, KEYED.id, first.seq, { ok: true, at: NOW })
    expect(late).toBe(second.states)
    const fresh = finishCheck(second.states, KEYED.id, second.seq, { ok: false, at: NOW })
    expect(statusOf(KEYED, fresh[KEYED.id], NOW)).toBe('not_connected')
  })

  it('접속 정보를 바꾸면 그 장비의 상태를 지우고, 바꾸기 전에 시작한 확인의 결과는 버린다', () => {
    const started = startCheck({}, KEYED.id)
    const reset = resetCheck(started.states, KEYED.id)
    expect(reset[KEYED.id].outcome).toBeNull()
    expect(reset[KEYED.id].checking).toBe(false)
    const late = finishCheck(reset, KEYED.id, started.seq, { ok: true, at: NOW })
    expect(late[KEYED.id].outcome).toBeNull()
    expect(statusOf(KEYED, late[KEYED.id], NOW)).toBe('unchecked')
  })
})

describe('빈자리와 이름', () => {
  const SIZES = [
    { w: 337, h: 460 },
    { w: 305, h: 460 },
    { w: 640, h: 460 },
  ]
  for (const size of SIZES) {
    it(`${size.w}px 너비에서 8대까지 서로 겹치지 않는다`, () => {
      const spots: { x: number; y: number }[] = []
      for (let index = 0; index < 8; index += 1) {
        spots.push(freeSpot(spots, size))
      }
      const px = spots.map((spot) => ({ x: spot.x * size.w, y: spot.y * size.h }))
      const center = { x: size.w / 2, y: size.h / 2 }
      for (let i = 0; i < px.length; i += 1) {
        expect(Math.hypot(px[i].x - center.x, px[i].y - center.y)).toBeGreaterThanOrEqual(SPOT_GAP_PX)
        for (let j = i + 1; j < px.length; j += 1) {
          expect(Math.hypot(px[i].x - px[j].x, px[i].y - px[j].y)).toBeGreaterThanOrEqual(SPOT_GAP_PX)
        }
      }
      for (const point of px) {
        expect(point.x).toBeGreaterThanOrEqual(30)
        expect(point.x).toBeLessThanOrEqual(size.w - 30)
        expect(point.y).toBeGreaterThanOrEqual(30)
        expect(point.y).toBeLessThanOrEqual(size.h - 30)
      }
    })
  }

  it('가장자리에 걸친 원은 맵 안으로 들인다(반지름만큼)', () => {
    const size = { w: 300, h: 400 }
    const inside = clampRatioFor({ x: -50, y: 900 }, size, 30)
    expect(inside.x * size.w).toBeCloseTo(30)
    expect(inside.y * size.h).toBeCloseTo(370)
    const pixel = clampPixel({ x: 1, y: 0 }, size, 30)
    expect(pixel.x).toBe(270)
    expect(pixel.y).toBe(30)
  })

  it('새 이름은 겹치지 않는다', () => {
    expect(nextName('Linux', [])).toBe('Linux 1')
    expect(nextName('Linux', ['linux 1', 'Linux 2'])).toBe('Linux 3')
    expect(nextName('VM', ['VM 1'])).toBe('VM 2')
  })
})

describe('그림의 좌표', () => {
  it('선은 원의 가장자리에서 멈춘다', () => {
    const end = edgePoint({ x: 0, y: 0 }, { x: 100, y: 0 }, 30)
    expect(end.x).toBeCloseTo(30)
    expect(end.y).toBeCloseTo(0)
    const ends = lineEnds({ x: 0, y: 0 }, { x: 0, y: 100 }, 40, 30)
    expect(ends.from.y).toBeCloseTo(40)
    expect(ends.to.y).toBeCloseTo(70)
  })

  it('팝업은 위에 놓고, 위에 자리가 없으면 아래, 가로는 맵 안에 둔다', () => {
    const box = { w: 400, h: 460 }
    const high = popupPlacement({ x: 200, y: 200, radius: 30 }, { w: 180, h: 90 }, box)
    expect(high.above).toBe(true)
    const top = popupPlacement({ x: 200, y: 40, radius: 30 }, { w: 180, h: 90 }, box)
    expect(top.above).toBe(false)
    expect(top.top).toBeGreaterThan(40)
    const edge = popupPlacement({ x: 395, y: 300, radius: 30 }, { w: 180, h: 90 }, box)
    expect(edge.left).toBeLessThanOrEqual(box.w - 180)
    expect(edge.left).toBeGreaterThanOrEqual(0)
  })

  it('화살표 키는 10px씩 옮기고 맵 밖으로 나가지 않는다', () => {
    expect(nudgeRatio(0.5, 10, 400)).toBeCloseTo(0.525)
    expect(nudgeRatio(0.99, 50, 400)).toBe(1)
    expect(nudgeRatio(0.01, -50, 400)).toBe(0)
  })

  it('5px보다 적게 움직이면 끌기가 아니다', () => {
    expect(isDragStart(3, 3)).toBe(false)
    expect(isDragStart(4, 4)).toBe(true)
  })

  it('연결됨은 실선, 연결 안 됨과 확인 전과 설정 필요는 점선이다', () => {
    expect(linkStyle('connected')).toEqual({ dashed: false, tone: 'ok' })
    expect(linkStyle('not_connected').dashed).toBe(true)
    expect(linkStyle('unchecked').dashed).toBe(true)
    expect(linkStyle('needs_setup').dashed).toBe(true)
  })
})

describe('"N대 중 M대" 문장', () => {
  it('고른 장비 수와 연결된 수를 적고, 내 PC는 연결된 것으로 센다', () => {
    const done: CheckStates = finishCheck(
      { [KEYED.id]: { seq: 1, checking: true, outcome: null } },
      KEYED.id,
      1,
      { ok: true, at: NOW },
    )
    expect(summaryText([WINDOWS, KEYED, PASSWORD], done, NOW)).toBe('측정할 장비 3대 중 2대 연결됨')
    expect(summaryText([WINDOWS, KEYED, PASSWORD], {}, NOW)).toBe('측정할 장비 3대 중 1대 연결됨')
    expect(summaryText([], {}, NOW)).toBe('측정할 장비를 고르세요.')
  })
})

describe('옮긴 자리와 알림 (2차 검수)', () => {
  it('저장된 자리가 옮기기 시작 뒤에 바뀌었으면 옮긴 자리를 버리고 저장된 자리를 보인다', () => {
    const pending = { ratio: { x: 0.3, y: 0.3 }, base: { x: 0.5, y: 0.5 } }
    expect(effectivePosition(pending, { x: 0.5, y: 0.5 })).toEqual({ x: 0.3, y: 0.3 })
    expect(effectivePosition(pending, { x: 0.9, y: 0.1 })).toEqual({ x: 0.9, y: 0.1 })
    expect(effectivePosition(undefined, { x: 0.2, y: 0.2 })).toEqual({ x: 0.2, y: 0.2 })
  })

  it('저장이 끝나 목록으로 돌아온 옮긴 자리는 지우고, 아직 저장되지 않은 자리는 둔다', () => {
    const pending = {
      1: { ratio: { x: 0.3, y: 0.3 }, base: { x: 0.5, y: 0.5 } },
      2: { ratio: { x: 0.6, y: 0.6 }, base: { x: 0.1, y: 0.1 } },
    }
    const stored = { 1: { x: 0.3, y: 0.3 }, 2: { x: 0.1, y: 0.1 } }
    expect(Object.keys(prunePending(pending, stored))).toEqual(['2'])
  })

  it('"모두 연결 확인" 알림: 키 장비가 없으면 확인할 장비가 없다고 쓰고, 시작했다고 하지 않는다', () => {
    expect(checkAllMessage(0, 0)).toBe('확인할 장비가 없습니다.')
    expect(checkAllMessage(0, 2)).toBe('확인할 장비가 없습니다. 비밀번호를 쓰는 장비 2대는 장비를 눌러 확인하세요.')
    expect(checkAllMessage(3, 0)).toBe('연결 확인을 시작했습니다. 최대 4대씩 확인합니다.')
    expect(checkAllMessage(3, 1)).toContain('비밀번호를 쓰는 장비 1대')
  })

  it('삭제를 묻는 중에는 질문만 보이고, 질문이 없으면 알림 글이 보인다', () => {
    expect(visibleNotice('질문', '알림')).toEqual({ kind: 'question', value: '질문' })
    expect(visibleNotice(null, '알림')).toEqual({ kind: 'notice', value: '알림' })
    expect(visibleNotice<string>(null, null)).toBeNull()
  })

  it('연결이 끊겨 결과를 모르면 연결 안 됨이 아니라 확인 전이다', () => {
    const lost = { seq: 1, checking: false, outcome: { ok: false, at: NOW, reason: 'x', unknown: true } }
    expect(statusOf(KEYED, lost, NOW)).toBe('unchecked')
  })

  it('넓은 화면(1130px)에서도 고리는 가로 280px을 넘지 않는다', () => {
    const size = { w: 1130, h: 460 }
    const spots: { x: number; y: number }[] = []
    for (let index = 0; index < 8; index += 1) {
      spots.push(freeSpot(spots, size))
    }
    for (const spot of spots) {
      expect(Math.abs(spot.x * size.w - size.w / 2)).toBeLessThanOrEqual(280 + 1)
    }
    const px = spots.map((spot) => ({ x: spot.x * size.w, y: spot.y * size.h }))
    for (let i = 0; i < px.length; i += 1) {
      for (let j = i + 1; j < px.length; j += 1) {
        expect(Math.hypot(px[i].x - px[j].x, px[i].y - px[j].y)).toBeGreaterThanOrEqual(SPOT_GAP_PX)
      }
    }
  })
})
