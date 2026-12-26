import { describe, expect, it } from 'vitest'
import { afterText, buildGraphData, byteTicks, compareProblem, compareRows, gapBands, hasMixedMemory, joinLines, lineStyle, mergePoints, metricsFor, orderTargets, pickBase, toLine, toPoints } from './series'

// 로컬 시각으로 만든 초 값. 테스트 기대값은 "2026-12-26 10:00:00"처럼 직접 적는다.
const at = (second: number) => new Date(2026, 11, 26, 10, 0, second).getTime() / 1000

describe('장비 색과 점선', () => {
  it('처음 네 장비는 색이 다르고 실선', () => {
    expect(lineStyle(0)).toEqual({ stroke: '#0072B2', dash: [] })
    expect(lineStyle(3)).toEqual({ stroke: '#7A3E9D', dash: [] })
  })
  it('다섯 번째부터는 색을 반복하고 점선', () => {
    expect(lineStyle(4)).toEqual({ stroke: '#0072B2', dash: [6, 4] })
  })
})

describe('공백 넣기 (간격 1초: 기준 3초)', () => {
  it('2초 차이는 공백이 아니다', () => {
    const line = toLine(toPoints([
      { time: '2026-12-26 10:00:00', value: 1 },
      { time: '2026-12-26 10:00:02', value: 2 },
    ]), 1)
    expect(line.ys).toEqual([1, 2])
  })
  it('3초 차이는 그 사이에 null을 넣는다', () => {
    const line = toLine(toPoints([
      { time: '2026-12-26 10:00:00', value: 1 },
      { time: '2026-12-26 10:00:02', value: 2 },
      { time: '2026-12-26 10:00:05', value: 3 },
    ]), 1)
    // 2초와 5초 사이의 가운데(3.5초)에 null
    expect(line.xs).toEqual([at(0), at(2), (at(2) + at(5)) / 2, at(5)])
    expect(line.ys).toEqual([1, 2, null, 3])
  })
})

describe('공백 넣기 (간격 5초: 기준 11초)', () => {
  it('10초 차이는 공백이 아니고 11초는 공백이다', () => {
    const ten = toLine(toPoints([
      { time: '2026-12-26 10:00:00', value: 1 },
      { time: '2026-12-26 10:00:10', value: 2 },
    ]), 5)
    expect(ten.ys).toEqual([1, 2])
    const eleven = toLine(toPoints([
      { time: '2026-12-26 10:00:00', value: 1 },
      { time: '2026-12-26 10:00:11', value: 2 },
    ]), 5)
    expect(eleven.ys).toEqual([1, null, 2])
  })
})

describe('서로 다른 시각의 장비 합치기', () => {
  it('다른 장비에만 있는 시각은 undefined, 공백 표시는 null로 남는다', () => {
    const a = toLine(toPoints([
      { time: '2026-12-26 10:00:01', value: 10 },
      { time: '2026-12-26 10:00:02', value: 20 },
    ]), 1)
    const b = toLine(toPoints([
      { time: '2026-12-26 10:00:02', value: 30 },
      { time: '2026-12-26 10:00:03', value: 40 },
    ]), 1)
    const joined = joinLines([a, b])
    expect(joined[0]).toEqual([at(1), at(2), at(3)])
    expect(joined[1]).toEqual([10, 20, undefined])  // 장비 b에는 1초와 3초 쪽 값이 없다
    expect(joined[2]).toEqual([undefined, 30, 40])
  })
  it('공백 표시 null은 합친 뒤에도 null이다', () => {
    const a = toLine(toPoints([
      { time: '2026-12-26 10:00:01', value: 1 },
      { time: '2026-12-26 10:00:05', value: 2 },
    ]), 1)
    const joined = joinLines([a])
    expect(joined[1]).toContain(null)
    expect(joined[1]).not.toContain(undefined)
  })
  it('빈 입력', () => {
    expect(joinLines([])).toEqual([[]])
  })
})

describe('값 읽기와 다시 받기', () => {
  it('읽을 수 없는 시각은 버리고 같은 초의 값은 모두 남긴다', () => {
    const points = toPoints([
      { time: '2026-12-26 10:00:02', value: 5 },
      { time: '2026-12-26 10:00:01', value: 4 },
      { time: '2026-12-26 10:00:02', value: 6 },
      { time: 'bad', value: 9 },
    ])
    expect(points).toEqual([{ t: at(1), v: 4 }, { t: at(2), v: 5 }, { t: at(2), v: 6 }])
  })
  it('같은 초의 최대값은 그래프 데이터에 그대로 남는다', () => {
    const line = toLine(toPoints([
      { time: '2026-12-26 10:00:01', value: 10 },
      { time: '2026-12-26 10:00:01', value: 90 },
      { time: '2026-12-26 10:00:01', value: 40 },
      { time: '2026-12-26 10:00:02', value: 20 },
    ]), 1)
    expect(line.ys).toEqual([10, 90, 40, 20])
    expect(Math.max(...(line.ys as number[]))).toBe(90)
    // 같은 1초 안에서 k/n초씩 나누어 그린다: 1, 1.33, 1.67, 2
    expect(line.xs[0]).toBeCloseTo(at(1), 6)
    expect(line.xs[1] - line.xs[0]).toBeCloseTo(1 / 3, 6)
    expect(line.xs[3]).toBeCloseTo(at(2), 6)
  })
  it('같은 초 안의 값끼리는 공백으로 보지 않는다', () => {
    const line = toLine(toPoints([
      { time: '2026-12-26 10:00:01', value: 1 },
      { time: '2026-12-26 10:00:01', value: 2 },
    ]), 1)
    expect(line.ys).toEqual([1, 2])
  })
  it('다시 받을 기준은 1초 앞이다', () => {
    expect(afterText(at(1))).toBe('2026-12-26 10:00:00')
  })
  it('새 값은 뒤에 이어 붙이고, 받은 첫 시각 뒤의 기존 값은 새 값으로 바꾼다', () => {
    const merged = mergePoints([{ t: at(1), v: 1 }, { t: at(2), v: 2 }], [{ t: at(2), v: 7 }, { t: at(3), v: 3 }])
    expect(merged).toEqual([{ t: at(1), v: 1 }, { t: at(2), v: 7 }, { t: at(3), v: 3 }])
  })
  it('같은 초의 늦은 값도 다시 받을 때 빠지지 않는다', () => {
    const first = toPoints([{ time: '2026-12-26 10:00:01', value: 10 }, { time: '2026-12-26 10:00:02', value: 20 }])
    const again = mergePoints(first, toPoints([
      { time: '2026-12-26 10:00:01', value: 10 },
      { time: '2026-12-26 10:00:02', value: 20 },
      { time: '2026-12-26 10:00:02', value: 25 },
    ]))
    expect(again.map((point) => point.v)).toEqual([10, 20, 25])
  })
  it('새 값이 없으면 그대로', () => {
    const existing = [{ t: at(1), v: 1 }]
    expect(mergePoints(existing, [])).toBe(existing)
  })
})

describe('결과 화면 계산', () => {
  it('장비는 등록 순서, perfmanager는 맨 뒤', () => {
    const targets = [{ name: 'perfmanager' }, { name: 'DB' }, { name: 'PC' }]
    expect(orderTargets(targets, ['PC', 'DB']).map((t) => t.name)).toEqual(['PC', 'DB', 'perfmanager'])
  })
  it('등록 목록에 없는 장비는 원래 순서로 뒤에 둔다', () => {
    const targets = [{ name: 'X' }, { name: 'PC' }, { name: 'Y' }]
    expect(orderTargets(targets, ['PC']).map((t) => t.name)).toEqual(['PC', 'X', 'Y'])
  })
  it('지표 순서와 종류별 지표', () => {
    expect(metricsFor('linux')).toEqual(['cpu_percent', 'mem_percent', 'disk_read_bytes_per_sec', 'disk_write_bytes_per_sec'])
    expect(metricsFor('self')).toEqual(['cpu_percent', 'mem_percent'])
    expect(metricsFor('windows')).toHaveLength(6)
  })
  it('측정 공백은 그래프 배경 구간이 된다', () => {
    const bands = gapBands([{ start: '2026-12-26 10:00:05', end: '2026-12-26 10:00:20', seconds: 15 }])
    expect(bands).toEqual([{ start: at(5), end: at(20) }])
  })
  it('한 개뿐인 장비는 점으로 표시하고 나머지 장비는 선', () => {
    const graph = buildGraphData([
      { name: 'PC', index: 0, intervalSec: 1, gaps: [], rows: [{ time: '2026-12-26 10:00:01', value: 5 }] },
      { name: 'DB', index: 2, intervalSec: 1, gaps: [], rows: [
        { time: '2026-12-26 10:00:01', value: 1 },
        { time: '2026-12-26 10:00:02', value: 2 },
      ] },
    ])
    expect(graph.lines).toEqual([
      { label: 'PC', index: 0, points: true },
      { label: 'DB', index: 2, points: false },
    ])
    expect(graph.data[0]).toEqual([at(1), at(2)])
  })
  it('그래프 데이터에도 같은 초의 최대값이 남고 공백 배경이 포함된다', () => {
    const graph = buildGraphData([
      { name: 'PC', index: 0, intervalSec: 1, gaps: [{ start: '2026-12-26 10:00:02', end: '2026-12-26 10:00:09', seconds: 7 }], rows: [
        { time: '2026-12-26 10:00:01', value: 10 },
        { time: '2026-12-26 10:00:01', value: 99 },
        { time: '2026-12-26 10:00:10', value: 20 },
      ] },
    ])
    expect(graph.data[1]).toContain(99)
    expect(graph.data[1]).toContain(null) // 1초와 10초 사이는 9초 차이라 끊긴다
    expect(graph.bands).toEqual([{ start: at(2), end: at(9) }])
  })
})

describe('공백 안의 null 확장(장비 둘 이상)', () => {
  it('장비 A의 공백 2~8초는 모두 null이고 값이 있는 시각은 그대로', () => {
    const a = toLine(toPoints([
      { time: '2026-12-26 10:00:00', value: 0 },
      { time: '2026-12-26 10:00:01', value: 1 },
      { time: '2026-12-26 10:00:09', value: 9 },
      { time: '2026-12-26 10:00:10', value: 10 },
    ]), 1)
    const b = toLine(toPoints(Array.from({ length: 11 }, (_, second) => ({
      time: `2026-12-26 10:00:${String(second).padStart(2, '0')}`,
      value: 100 + second,
    }))), 1)
    const column = joinLines([a, b])[1]
    expect(column[0]).toBe(0)
    expect(column[1]).toBe(1)
    expect(column.slice(2, 9)).toEqual([null, null, null, null, null, null, null])
    expect(column[9]).toBe(9)
    expect(column[10]).toBe(10)
  })
  it('간격만 달라 비어 있는 곳은 공백이 아니므로 undefined로 남는다', () => {
    const a = toLine(toPoints([0, 2, 4, 6, 8, 10].map((second) => ({ time: `2026-12-26 10:00:${String(second).padStart(2, '0')}`, value: second }))), 1)
    const b = toLine(toPoints(Array.from({ length: 11 }, (_, second) => ({
      time: `2026-12-26 10:00:${String(second).padStart(2, '0')}`,
      value: second,
    }))), 1)
    const column = joinLines([a, b])[1]
    expect((column as (number | null | undefined)[]).filter((value) => value === null)).toHaveLength(0)
    expect(column[1]).toBeUndefined()
    expect(column[3]).toBeUndefined()
    expect(column[4]).toBe(4)
  })
})

describe('바이트 축 눈금', () => {
  it('0이면 0 하나', () => {
    expect(byteTicks(0)).toEqual([0])
  })
  it('1024의 배수로 고른다', () => {
    expect(byteTicks(7 * 1024)).toEqual([0, 2048, 4096, 6144])
    expect(byteTicks(100 * 1024 * 1024)).toEqual([0, 20971520, 41943040, 62914560, 83886080, 104857600])
  })
})

describe('비교 계산', () => {
  const side = (name: string, kind: string, metrics: Record<string, { count: number; avg: number; max: number; p95: number }>) =>
    ({ name, kind, metrics })
  const cpu = (avg: number) => ({ count: 10, avg, max: avg, p95: avg })

  it('기준이 0이면 증감률은 null, 차이는 계산된다', () => {
    const rows = compareRows([side('PC', 'windows', { cpu_percent: cpu(0) })], [side('PC', 'windows', { cpu_percent: cpu(5) })])
    const avg = rows.find((row) => row.metric === 'cpu_percent' && row.stat === 'avg')
    expect(avg?.diff).toBe(5)
    expect(avg?.percent).toBeNull()
  })
  it('음수 차이와 증감률', () => {
    const rows = compareRows([side('PC', 'windows', { cpu_percent: cpu(10) })], [side('PC', 'windows', { cpu_percent: cpu(7) })])
    const avg = rows.find((row) => row.metric === 'cpu_percent' && row.stat === 'avg')
    expect(avg?.diff).toBeCloseTo(-3, 10)
    expect(avg?.percent).toBeCloseTo(-30, 10)
  })
  it('한쪽에만 있는 장비는 없는 쪽이 null이고 차이도 null', () => {
    const rows = compareRows([side('DB', 'linux', { cpu_percent: cpu(4) })], [])
    const avg = rows.find((row) => row.metric === 'cpu_percent' && row.stat === 'avg')
    expect(avg?.base).toBe(4)
    expect(avg?.other).toBeNull()
    expect(avg?.diff).toBeNull()
  })
  it('이름이 같아도 종류가 다르면 따로 나온다', () => {
    const rows = compareRows(
      [side('PC', 'windows', { cpu_percent: cpu(4) })],
      [side('PC', 'linux', { cpu_percent: cpu(6) })],
    )
    const windows = rows.filter((row) => row.kind === 'windows')
    const linux = rows.filter((row) => row.kind === 'linux')
    expect(windows.every((row) => row.other === null)).toBe(true)
    expect(linux.every((row) => row.base === null)).toBe(true)
  })
  it('자체 사용량도 표에서 비교한다', () => {
    const rows = compareRows([side('perfmanager', 'self', { cpu_percent: cpu(1) })], [side('perfmanager', 'self', { cpu_percent: cpu(3) })])
    expect(rows.find((row) => row.kind === 'self' && row.stat === 'avg' && row.metric === 'cpu_percent')?.diff).toBe(2)
  })
  it('기준 시작 뒤 지난 시간으로 그래프를 그린다(origin)', () => {
    const graph = buildGraphData([
      { name: '기준', index: 0, intervalSec: 1, gaps: [], origin: at(0), rows: [{ time: '2026-12-26 10:00:03', value: 5 }] },
    ])
    expect(graph.data[0]).toEqual([3])
  })
  it('간격이 다르면 각 측정의 간격으로 공백을 판단한다', () => {
    const rows = [
      { time: '2026-12-26 10:00:00', value: 1 },
      { time: '2026-12-26 10:00:01', value: 2 },
      { time: '2026-12-26 10:00:04', value: 3 }, // 3초 차이
    ]
    const graph = buildGraphData([
      { name: '기준', index: 0, intervalSec: 1, gaps: [], rows }, // 기준 3초 → 공백
      { name: '비교', index: 1, intervalSec: 2, gaps: [], rows }, // 비교 5초 → 공백 아님
    ])
    expect(graph.data[1]).toContain(null)
    expect(graph.data[2]).not.toContain(null)
  })
  it('한쪽에만 값이 있는 그래프도 점이나 선으로 그린다', () => {
    const graph = buildGraphData([
      { name: '기준', index: 0, intervalSec: 1, gaps: [], rows: [{ time: '2026-12-26 10:00:01', value: 1 }] },
    ])
    expect(graph.lines).toEqual([{ label: '기준', index: 0, points: true, stroke: undefined, dash: undefined }])
  })
  it('기준은 먼저 시작한 쪽, 같으면 번호가 작은 쪽', () => {
    const later = { id: 5, started_at: '2026-12-26 11:00:00' }
    const earlier = { id: 9, started_at: '2026-12-26 10:00:00' }
    expect(pickBase(later, earlier)[0].id).toBe(9)
    const sameA = { id: 2, started_at: '2026-12-26 10:00:00' }
    const sameB = { id: 7, started_at: '2026-12-26 10:00:00' }
    expect(pickBase(sameB, sameA)[0].id).toBe(2)
  })
  it('같은 측정, 다른 프로젝트, 진행 중은 이유를 돌려준다', () => {
    const a = { id: 1, project_id: 1, status: 'completed' }
    expect(compareProblem(1, a, a)).toContain('같은 측정')
    expect(compareProblem(1, a, { id: 2, project_id: 2, status: 'completed' })).toContain('프로젝트')
    expect(compareProblem(1, a, { id: 2, project_id: 1, status: 'running' })).toContain('진행 중')
    expect(compareProblem(1, a, { id: 2, project_id: 1, status: 'failed' })).toBeNull()
  })
  it('메모리 안내는 Windows와 Linux 메모리가 함께 있을 때만', () => {
    expect(hasMixedMemory([{ kind: 'windows', hasMemory: true }, { kind: 'linux', hasMemory: false }])).toBe(false)
    expect(hasMixedMemory([{ kind: 'windows', hasMemory: true }, { kind: 'linux', hasMemory: true }])).toBe(true)
  })
})

describe('길이가 다른 비교', () => {
  it('길이가 다른 두 측정도 같은 가로축에 합치고, 짧은 쪽 끝은 undefined', () => {
    const short = Array.from({ length: 3 }, (_, second) => ({ time: `2026-12-26 10:00:0${second}`, value: 1 + second }))
    const long = Array.from({ length: 11 }, (_, second) => ({
      time: `2026-12-26 10:00:${String(second).padStart(2, '0')}`,
      value: 100 + second,
    }))
    const graph = buildGraphData([
      { name: '기준', index: 0, intervalSec: 1, gaps: [], origin: at(0), rows: short },
      { name: '비교', index: 1, intervalSec: 1, gaps: [], origin: at(0), rows: long },
    ])
    expect(graph.data[0]).toHaveLength(11)
    expect(graph.data[1].slice(0, 3)).toEqual([1, 2, 3])
    expect(graph.data[1][5]).toBeUndefined()
    expect(graph.data[2][10]).toBe(110)
  })
})
