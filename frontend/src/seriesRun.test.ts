// 차례로 재기(사이클 17)의 순수 판단 테스트: 접속자 수 칸 검사, 쉬는 시간, 요약과 진행 글자.
import { describe, expect, it } from 'vitest'
import { approxText, cellText, followingAtOpen, followTarget, isSeries, parseUsers, progressText, restOf, seriesSeconds, seriesSummary, seriesTable } from './seriesRun'

describe('접속자 수 칸', () => {
  it('쉼표로 여러 값을 읽는다. 앞뒤 공백은 뗀다', () => {
    expect(parseUsers('10, 50, 100')).toEqual({ ok: true, users: [10, 50, 100] })
    expect(parseUsers('  7  ')).toEqual({ ok: true, users: [7] })
  })
  it('형식이 틀리면 한 문장으로 알린다', () => {
    const message = '접속자 수는 1부터 1000까지의 정수를 쉼표로 나눠 입력하세요.'
    expect(parseUsers('10,,50')).toEqual({ ok: false, message })
    expect(parseUsers('10, abc')).toEqual({ ok: false, message })
    expect(parseUsers('1.5')).toEqual({ ok: false, message })
    expect(parseUsers('0, 5')).toEqual({ ok: false, message })
    expect(parseUsers('5, 1001')).toEqual({ ok: false, message })
    expect(parseUsers('')).toEqual({ ok: false, message })
  })
  it('같은 값을 두 번 넣으면 막는다', () => {
    expect(parseUsers('10, 50, 10')).toEqual({ ok: false, message: '접속자 수가 같은 값으로 두 번 들어 있습니다.' })
  })
  it('열 개를 넘으면 막는다', () => {
    const list = Array.from({ length: 11 }, (_, i) => i + 1).join(',')
    expect(parseUsers(list)).toEqual({ ok: false, message: '접속자 수는 한 번에 10개까지 넣을 수 있습니다.' })
    expect(parseUsers(Array.from({ length: 10 }, (_, i) => i + 1).join(',')).ok).toBe(true)
  })
  it('한 값은 단일 측정이고, 두 값부터 차례로 잰다', () => {
    expect(isSeries([10])).toBe(false)
    expect(isSeries([10, 50])).toBe(true)
  })
})

describe('사이 쉬는 시간', () => {
  it('0부터 600까지의 정수만 받는다', () => {
    expect(restOf('0')).toBe(0)
    expect(restOf('600')).toBe(600)
    expect(restOf('601')).toBeNull()
    expect(restOf('-1')).toBeNull()
    expect(restOf('')).toBeNull()
    expect(restOf('1.5')).toBeNull()
  })
})

describe('요약과 진행 글자', () => {
  it('전체 시간은 n번 재고 n-1번 쉰다. 1분씩 3번, 10초 쉬면 3분 20초', () => {
    expect(seriesSeconds(3, 60, 10)).toBe(200)
    expect(approxText(200)).toBe('약 3분 20초')
    expect(seriesSummary([10, 50, 100], 60, 10)).toBe('접속자 10, 50, 100명 · 3번 · 약 3분 20초')
  })
  it('쉬는 시간이 0이면 쉬지 않고 잰다. 초만이거나 분만이면 그것만 쓴다', () => {
    expect(seriesSeconds(2, 30, 0)).toBe(60)
    expect(approxText(60)).toBe('약 1분')
    expect(approxText(45)).toBe('약 45초')
  })
  it('진행 줄은 지금 몇 번째인지와 그 접속자 수를 보인다', () => {
    expect(progressText(1, [10, 50, 100])).toBe('2 / 3 · 접속자 50명')
    expect(progressText(0, [10, 50, 100])).toBe('1 / 3 · 접속자 10명')
    expect(progressText(3, [10, 50, 100])).toBe('3 / 3 · 접속자 100명')
  })
})

describe('측정 화면이 차례를 따라가는 규칙', () => {
  it('열 때 보던 측정이 가장 최근이었을 때만 따라간다', () => {
    expect(followingAtOpen(23, [23])).toBe(true)
    expect(followingAtOpen(23, [23, 24])).toBe(false) // 앞 측정을 일부러 다시 연 경우
    expect(followingAtOpen(23, [])).toBe(false)
  })
  it('보고 있는 측정이 끝났고 더 나중 측정이 있으면 그 측정으로 간다', () => {
    expect(followTarget(23, [23, 24, 25], true)).toBe(25) // 중간 측정을 놓쳐도 최근 측정으로 간다
    expect(followTarget(23, [23, 24], false)).toBeNull() // 아직 끝나지 않았다
    expect(followTarget(25, [23, 24, 25], true)).toBeNull() // 이미 최근 측정이다
    expect(followTarget(99, [23, 24], true)).toBeNull() // 차례의 측정이 아니다
  })
})

describe('차례 결과 표', () => {
  it('행은 접속자 수, 열은 요청과 장비마다의 CPU·메모리, 없는 값은 -', () => {
    const table = seriesTable([
      { users: 10, overall: { count: 100, rps: 10, avg: 120, p95: 200, failure_percent: 0 }, devices: { DB: { cpu: 12.5, mem: 40 } } },
      { users: 50, overall: null, devices: { DB: { cpu: 30, mem: 41 }, WEB: { cpu: 5, mem: 20 } } },
    ])
    expect(table.devices).toEqual(['DB', 'WEB'])
    expect(table.rows[0]).toEqual({
      users: 10, count: 100, rps: 10, avg: 120, p95: 200, failure: 0,
      cells: { DB: { cpu: 12.5, mem: 40 }, WEB: { cpu: null, mem: null } },
    })
    expect(table.rows[1].count).toBeNull()
    expect(table.rows[1].cells.WEB).toEqual({ cpu: 5, mem: 20 })
  })
  it('없는 값은 -로 보이고 0으로 채우지 않는다', () => {
    expect(cellText(null)).toBe('-')
    expect(cellText(12.345)).toBe('12.3')
    expect(cellText(0, 0)).toBe('0')
  })
})

// 측정 비교 평균의 "까지"(사이클 44 추가): 끊긴 쪽의 평균 칸에만 붙는다.
describe('compareRows 까지 값', () => {
  it('평균 행에만 끊긴 초를 싣고, 없는 쪽은 비운다', async () => {
    const { compareRows } = await import('./series')
    const summary = { count: 3, avg: 10, max: 12, p95: 11.8 }
    const base = [{ name: '이 PC', kind: 'windows', metrics: { cpu_percent: summary }, shortUntilSec: 6 }]
    const other = [{ name: '이 PC', kind: 'windows', metrics: { cpu_percent: summary }, shortUntilSec: null }]
    const rows = compareRows(base, other)
    const avg = rows.find((row) => row.metric === 'cpu_percent' && row.stat === 'avg')
    const max = rows.find((row) => row.metric === 'cpu_percent' && row.stat === 'max')
    expect(avg?.baseShortUntilSec).toBe(6)
    expect(avg?.otherShortUntilSec).toBeNull()
    expect(max?.baseShortUntilSec).toBeUndefined()
  })
})
