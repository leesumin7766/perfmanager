// 28단계 파트 D 순수 판단 테스트: 탭 주소, 처음 탭, 숫자 칸 여덟 개, 지금 값, 진행률, ▲▼, 답변 이동, 문제 대상.
import { describe, expect, it } from 'vitest'
import { availableRunViews, deltaMark, failureIsBad, isFresh, kpiLimit, problemTargets, progressPercent, resolveRunView, rowsForStat, runViewOf, stepIndex } from './resultRules'

describe('측정 화면의 탭', () => {
  it('장비와 부하만 있으면 요청, 그래프, 통계, 대상이 보인다', () => {
    expect(availableRunViews({ load: true, llm: false, devices: true })).toEqual(['requests', 'graphs', 'stats', 'targets'])
  })

  it('LLM 측정은 답변 탭이 있고, 장비가 없으면 통계와 그래프가 없다', () => {
    expect(availableRunViews({ load: false, llm: true, devices: false })).toEqual(['answers', 'targets'])
  })

  it('주소의 view가 보이는 탭이면 그 탭을, 아니면 처음 탭을 쓴다', () => {
    const all = availableRunViews({ load: true, llm: true, devices: true })
    expect(resolveRunView('stats', all, true)).toBe('stats')
    expect(resolveRunView('answers', ['graphs', 'targets'], false)).toBe('graphs')
    expect(resolveRunView(null, all, true)).toBe('answers')
    expect(resolveRunView(null, ['requests', 'targets'], false)).toBe('requests')
    expect(resolveRunView(null, ['targets'], false)).toBe('targets')
  })

  it('처음 탭은 부하와 장비만이면 그래프다', () => {
    expect(resolveRunView(null, availableRunViews({ load: true, llm: false, devices: true }), false)).toBe('graphs')
  })

  it('알 수 없는 view 값은 없는 것으로 본다', () => {
    expect(runViewOf('graphs')).toBe('graphs')
    expect(runViewOf('nope')).toBeNull()
    expect(runViewOf(null)).toBeNull()
  })
})

describe('숫자 칸과 지금 값', () => {
  it('여덟 개까지 먼저 보이고 나머지는 모두 보기로 연다', () => {
    const items = Array.from({ length: 10 }, (_, i) => i)
    expect(kpiLimit(items, false)).toEqual({ shown: [0, 1, 2, 3, 4, 5, 6, 7], hidden: 2 })
    expect(kpiLimit(items, true)).toEqual({ shown: items, hidden: 0 })
    expect(kpiLimit([1, 2], false).hidden).toBe(0)
  })

  it('마지막 값이 max(5초, 간격×3)보다 오래되면 지금 값이 아니다', () => {
    expect(isFresh(null, 100, 1)).toBe(false)
    expect(isFresh(100, 104, 1)).toBe(true) // 간격 1초면 5초 안
    expect(isFresh(100, 106, 1)).toBe(false)
    expect(isFresh(100, 112, 5)).toBe(true) // 간격 5초면 15초 안
    expect(isFresh(100, 116, 5)).toBe(false)
  })

  it('실패율은 0보다 크면 나쁘다. 값이 없으면 나쁘지 않다', () => {
    expect(failureIsBad(0)).toBe(false)
    expect(failureIsBad(0.5)).toBe(true)
    expect(failureIsBad(null)).toBe(false)
  })

  it('진행률은 0에서 100 사이이고, 시간이 없으면 없다', () => {
    expect(progressPercent(30, 120)).toBe(25)
    expect(progressPercent(500, 120)).toBe(100)
    expect(progressPercent(10, null)).toBeNull()
  })
})

describe('표의 증감과 통계 고르기', () => {
  it('커지면 ▲, 작아지면 ▼, 그 밖에는 빈 칸이다', () => {
    expect(deltaMark(3)).toBe('▲')
    expect(deltaMark(-0.1)).toBe('▼')
    expect(deltaMark(0)).toBe('')
    expect(deltaMark(null)).toBe('')
  })

  it('통계 고르기는 한 가지 통계의 줄만 남긴다', () => {
    const rows = [
      { stat: 'avg', v: 1 },
      { stat: 'max', v: 2 },
      { stat: 'avg', v: 3 },
    ]
    expect(rowsForStat(rows, 'avg').map((row) => row.v)).toEqual([1, 3])
    expect(rowsForStat(rows, 'p95')).toEqual([])
  })
})

describe('답변 이동과 문제 대상', () => {
  it('질문 번호는 1부터 전체 수까지만 간다', () => {
    expect(stepIndex(1, 3, -1)).toBe(1)
    expect(stepIndex(3, 3, 1)).toBe(3)
    expect(stepIndex(2, 3, 1)).toBe(3)
    expect(stepIndex(1, 0, 1)).toBe(1)
  })

  it('실패했거나 시작하지 못한 대상만 문제로 본다', () => {
    const targets = [
      { name: 'A', status: 'completed', error: null, start_result: null },
      { name: 'B', status: 'failed', error: '연결이 끊겼습니다.', start_result: null },
      { name: 'C', status: 'failed', error: null, start_result: 'not_connected' },
    ]
    expect(problemTargets(targets)).toEqual([
      { name: 'B', reason: '연결이 끊겼습니다.' },
      { name: 'C', reason: '이유가 없습니다.' },
    ])
  })
})

// 주소의 view: 새로 고침과 뒤로 가기에서 같은 탭이 남는다.
import { parseRoute, routeHref } from './route'

describe('측정 주소의 view', () => {
  it('view가 있으면 읽고, 없으면 view가 없는 주소다', () => {
    expect(parseRoute('#/runs/7?view=stats')).toEqual({ name: 'run', id: 7, view: 'stats' })
    expect(parseRoute('#/runs/7')).toEqual({ name: 'run', id: 7 })
    expect(parseRoute('#/runs/7?view=nope')).toEqual({ name: 'run', id: 7 })
  })

  it('주소를 만들면 view를 붙이고, 없으면 붙이지 않는다', () => {
    expect(routeHref({ name: 'run', id: 7, view: 'answers' })).toBe('#/runs/7?view=answers')
    expect(routeHref({ name: 'run', id: 7 })).toBe('#/runs/7')
    expect(parseRoute(routeHref({ name: 'run', id: 3, view: 'targets' }))).toEqual({ name: 'run', id: 3, view: 'targets' })
  })
})
