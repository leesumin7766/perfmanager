// JMeter 묶음과 실패 코드 화면 테스트. 값은 서버가 계산한 것을 그대로 넣고, 여기서는 표시와 비교 순서만 본다.
import { describe, expect, it } from 'vitest'
import type { LoadName, LoadResult, LoadSummary } from './api'
import { formatLoadField } from './format'
import { alignOldGroups, codeLabel, codesText, isMixedOldResult, loadCompareRows, MIXED_NOTE } from './load'
import { loadSummaryItems } from './ui'

function summary(overrides: Partial<LoadSummary> = {}): LoadSummary {
  return {
    count: 1,
    failed: 0,
    failure_percent: 0,
    avg: 10,
    median: 10,
    p95: 10,
    p99: 10,
    max: 10,
    rps: null,
    ...overrides,
  }
}

function name(value: string, overrides: Partial<LoadSummary> = {}, codes?: LoadName['codes']): LoadName {
  return { name: value, ...summary(overrides), ...(codes === undefined ? {} : { codes }) }
}

function result(parts: Partial<LoadResult> = {}): LoadResult {
  return {
    tool: 'jmeter',
    overall: summary({ count: 9, failed: 1, failure_percent: 100 / 9, avg: 21.5, p95: 38.4 }),
    names: [],
    late_samples: 0,
    unpaired_requests: 0,
    threshold_failed: false,
    ...parts,
  }
}

describe('실패 코드 표시', () => {
  it('2xx와 3xx는 실패로 판정했다고 적는다', () => {
    expect(codeLabel('200')).toBe('200(실패로 판정)')
    expect(codeLabel('301')).toBe('301(실패로 판정)')
    expect(codeLabel('403')).toBe('403')
    expect(codeLabel('오류 1000')).toBe('오류 1000')
  })

  it('코드와 건수를 "403 × 12" 꼴로 잇는다. 없으면 -다', () => {
    expect(codesText([{ code: '403', count: 12 }, { code: '200', count: 3 }])).toBe('403 × 12, 200(실패로 판정) × 3')
    expect(codesText([])).toBe('-')
    expect(codesText(undefined)).toBe('-')
  })
})

describe('옛 결과 안내', () => {
  it('JMeter 시나리오 파일이고 묶음 정보가 없을 때만 안내한다', () => {
    expect(isMixedOldResult('jmeter', false, {})).toBe(true)
    expect(isMixedOldResult('jmeter', false, { groups: [] })).toBe(false)
    expect(isMixedOldResult('jmeter', true, {})).toBe(false) // 주소만 넣기는 묶음이 없다
    expect(isMixedOldResult('k6', false, {})).toBe(false)
    expect(MIXED_NOTE).toBe('이 측정은 묶음과 개별 요청을 함께 센 값일 수 있습니다. 묶음 이름의 줄을 보세요.')
  })
})

describe('비교 행 순서와 구별', () => {
  const base = result({ groups: [name('X', { avg: 70 })], names: [name('X', { avg: 10 })] })
  const other = result({ groups: [name('X', { avg: 90 })], names: [name('X', { avg: 20 })] })
  const rows = loadCompareRows(base, other)

  it('묶음 행을 맨 앞에 두고, 전체, 요청 이름 행 순서다', () => {
    expect(rows[0].group).toBe('group')
    expect(rows[0].name).toBe('X')
    const groupsEnd = rows.findIndex((row) => row.group === 'overall')
    expect(groupsEnd).toBe(9) // 묶음 X의 지표 9개
    expect(rows.slice(0, 9).every((row) => row.group === 'group')).toBe(true)
    expect(rows[groupsEnd + 9].group).toBe('name')
  })

  it('같은 이름의 묶음과 요청을 섞지 않는다', () => {
    const groupAvg = rows.find((row) => row.group === 'group' && row.field === 'avg')
    const nameAvg = rows.find((row) => row.group === 'name' && row.field === 'avg')
    expect(groupAvg).toMatchObject({ base: 70, other: 90, diff: 20 })
    expect(nameAvg).toMatchObject({ base: 10, other: 20, diff: 10, percent: 100 })
  })

  it('옛 결과에는 묶음 행이 없다', () => {
    const oldRows = loadCompareRows(result({ names: [name('X')] }), result({ names: [name('X')] }))
    expect(oldRows.some((row) => row.group === 'group')).toBe(false)
    expect(oldRows[0].group).toBe('overall')
  })
})

describe('묶음 행의 이름', () => {
  it('묶음 행은 실행 수와 초당 실행 수로 보이고, 요청 행은 그대로다', () => {
    const rows = loadCompareRows(result({ groups: [name('X')] }), result({ groups: [name('X')] }), [])
    expect(rows.find((row) => row.group === 'group' && row.field === 'count')?.metric).toBe('실행 수')
    expect(rows.find((row) => row.group === 'group' && row.field === 'rps')?.metric).toBe('초당 실행 수')
    expect(rows.find((row) => row.group === 'overall' && row.field === 'count')?.metric).toBe('요청 수')
    expect(rows.find((row) => row.group === 'overall' && row.field === 'rps')?.metric).toBe('초당 요청 수')
  })
})

describe('옛 결과와 새 결과 맞추기(비교 화면에서만)', () => {
  const oldOnly = result({ names: [name('X', { avg: 10 })] }) // 옛 JMeter 결과: 묶음과 요청이 섞여 있다
  const fresh = result({ groups: [name('X', { avg: 90 })], names: [] })

  it('옛 값을 반대쪽 묶음 행에 놓고 요청 이름 행에서는 뺀다', () => {
    const aligned = alignOldGroups(oldOnly, fresh, true, false)
    expect(aligned.base?.groups?.map((item) => item.name)).toEqual(['X'])
    expect(aligned.base?.groups?.[0].avg).toBe(10)
    expect(aligned.base?.names).toEqual([])
    const rows = loadCompareRows(aligned.base, aligned.other)
    const groupAvg = rows.find((row) => row.group === 'group' && row.field === 'avg')
    expect(groupAvg).toMatchObject({ base: 10, other: 90, diff: 80 })
    expect(rows.some((row) => row.group === 'name' && row.name === 'X')).toBe(false)
  })

  it('기준과 비교를 바꿔도 같게 옮긴다', () => {
    const aligned = alignOldGroups(fresh, oldOnly, false, true)
    expect(aligned.other?.groups?.[0].avg).toBe(10)
    expect(aligned.other?.names).toEqual([])
    expect(aligned.base).toBe(fresh)
  })

  it('반대쪽 요청 이름에도 같은 이름이 있으면 옮기지 않는다', () => {
    const both = result({ groups: [name('X', { avg: 90 })], names: [name('X', { avg: 50 })] })
    const aligned = alignOldGroups(oldOnly, both, true, false)
    expect(aligned.base).toBe(oldOnly)
    expect(aligned.other).toBe(both)
  })

  it('둘 다 옛 결과이거나 둘 다 새 결과면 그대로 둔다', () => {
    expect(alignOldGroups(oldOnly, oldOnly, true, true)).toEqual({ base: oldOnly, other: oldOnly })
    expect(alignOldGroups(fresh, fresh, false, false)).toEqual({ base: fresh, other: fresh })
  })

  it('k6 옛 결과는 옮기지 않는다', () => {
    const k6Old = result({ tool: 'k6', names: [name('X', { avg: 10 })] })
    const aligned = alignOldGroups(k6Old, fresh, false, false)
    expect(aligned.base).toBe(k6Old)
    expect(aligned.other).toBe(fresh)
  })

  it('묶음 이름이 옛 요청 이름에 없으면 옮기지 않는다', () => {
    const aligned = alignOldGroups(result({ names: [name('Y')] }), fresh, true, false)
    expect(aligned.base?.names.map((item) => item.name)).toEqual(['Y'])
    expect(aligned.base?.groups).toBeUndefined()
  })
})

describe('요약 칸', () => {
  it('묶음이 하나면 묶음 평균을 맨 앞에 보이고, 나머지는 개별 요청이라고 적는다', () => {
    const items = loadSummaryItems(result({ groups: [name('1명 1회', { avg: 123 })] }))
    expect(items).toHaveLength(5)
    expect(items[0].label).toBe('묶음 평균(ms) · 1명 1회')
    expect(items[0].value).toBe(formatLoadField('avg', 123)) // 묶음 줄의 값과 같다
    expect(items.map((item) => item.label)).toEqual([
      '묶음 평균(ms) · 1명 1회',
      '개별 요청 수',
      '초당 개별 요청 수',
      '개별 요청 95백분위 응답 시간(ms)',
      '개별 요청 실패율',
    ])
  })

  it('묶음이 둘 이상이면 묶음을 합친 평균을 만들지 않는다', () => {
    const items = loadSummaryItems(result({ groups: [name('A'), name('B')] }))
    expect(items).toHaveLength(4)
    expect(items.every((item) => !item.label.startsWith('묶음 평균'))).toBe(true)
  })

  it('옛 결과는 지금과 같은 칸이다', () => {
    const items = loadSummaryItems(result())
    expect(items.map((item) => item.label)).toEqual(['요청 수', '초당 요청 수', '95백분위 응답 시간(ms)', '실패율'])
  })
})
