import { describe, expect, it } from 'vitest'
import type { LoadResult, RunStats } from './api'
import { deviceSummaryItems, llmSummaryItems, loadSummaryItems, nextTabIndex, targetSummary } from './ui'

describe('탭 키보드 조작', () => {
  it('오른쪽과 왼쪽 화살표는 한 칸씩 옮기고 끝에서 돈다', () => {
    expect(nextTabIndex(3, 0, 'ArrowRight')).toBe(1)
    expect(nextTabIndex(3, 2, 'ArrowRight')).toBe(0)
    expect(nextTabIndex(3, 0, 'ArrowLeft')).toBe(2)
    expect(nextTabIndex(3, 1, 'ArrowLeft')).toBe(0)
  })
  it('Home과 End는 처음과 끝으로 간다. 다른 키는 그대로 둔다', () => {
    expect(nextTabIndex(3, 1, 'Home')).toBe(0)
    expect(nextTabIndex(3, 0, 'End')).toBe(2)
    expect(nextTabIndex(3, 1, 'Enter')).toBe(1)
    expect(nextTabIndex(0, 0, 'ArrowRight')).toBe(0)
  })
})

describe('장비 상태 표를 접는 조건', () => {
  const ok = { kind: 'windows', status: 'completed', error: null, missing_metrics: [] }
  it('모두 완료이고 오류와 빠진 항목이 없으면 접는다. 장비 수를 한 줄에 쓴다', () => {
    const summary = targetSummary([ok, { ...ok, kind: 'linux' }, { ...ok, kind: 'self', error: null }])
    expect(summary).toEqual({ collapsed: true, text: '장비 2대 모두 정상' })
  })
  it('오류가 하나라도 있으면 펼친다', () => {
    expect(targetSummary([ok, { ...ok, error: '수집이 실패했습니다.' }]).collapsed).toBe(false)
  })
  it('빠진 항목이 있거나 실행 중이면 펼친다', () => {
    expect(targetSummary([{ ...ok, missing_metrics: ['disk'] }]).collapsed).toBe(false)
    expect(targetSummary([{ ...ok, status: 'running' }]).collapsed).toBe(false)
  })
  it('장비가 없으면 측정 대상 수로 쓴다. 대상이 없으면 펼친다', () => {
    expect(targetSummary([{ kind: 'llm', status: 'completed', error: null, missing_metrics: [] }]).text).toBe(
      '측정 대상 1개 모두 정상',
    )
    expect(targetSummary([])).toEqual({ collapsed: false, text: '' })
  })
})

describe('요약 숫자 고르기', () => {
  it('장비마다 CPU와 메모리의 평균과 최대를 고른다. 값이 없는 지표는 뺀다', () => {
    const items = deviceSummaryItems([
      { name: 'PC', metrics: { cpu_percent: { count: 3, avg: 37.5, max: 71.25, p95: 60 } } },
      { name: '서버', metrics: { mem_percent: { count: 2, avg: 50, max: 60, p95: 58 } } },
    ])
    expect(items).toEqual([
      { label: 'PC CPU 평균', value: '37.5%' },
      { label: 'PC CPU 최대', value: '71.3%' },
      { label: '서버 메모리 평균', value: '50.0%' },
      { label: '서버 메모리 최대', value: '60.0%' },
    ])
  })

  it('부하는 요청 수, 초당 요청 수, 95백분위, 실패율을 고르고 결과가 없으면 비운다', () => {
    const result: LoadResult = {
      tool: 'k6',
      overall: { count: 1234, failed: 5, failure_percent: 0.4, avg: 12, median: 10, p95: 33.3, p99: 40, max: 50, rps: null },
      names: [],
      late_samples: 0,
      unpaired_requests: 0,
      threshold_failed: false,
    }
    expect(loadSummaryItems(result)).toEqual([
      { label: '요청 수', value: '1,234' },
      { label: '초당 요청 수', value: '-' },
      { label: '95백분위 응답 시간(ms)', value: '33.3' },
      { label: '실패율', value: '0.4%' },
    ])
    expect(loadSummaryItems(null)).toEqual([])
  })

  it('LLM은 모델마다 전체 응답 시간 평균과 생성 속도 평균을 고른다', () => {
    const stats: RunStats = {
      run_id: 1,
      targets: [
        {
          name: '모델A',
          gaps: [],
          metrics: {
            llm_total_sec: { count: 2, avg: 2.5, max: 3, p95: 3 },
            llm_tokens_per_sec: { count: 2, avg: 20, max: 22, p95: 22 },
          },
        },
        { name: '모델B', gaps: [], metrics: {} },
      ],
    }
    expect(llmSummaryItems([{ name: '모델A' }, { name: '모델B' }], stats)).toEqual([
      { label: '모델A 전체 응답 평균', value: '2.50초' },
      { label: '모델A 생성 속도 평균', value: '20.0 토큰/초' },
    ])
    expect(llmSummaryItems([{ name: '모델A' }], null)).toEqual([])
  })
})
