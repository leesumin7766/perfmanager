// 예시 질문과 예상 요청 수(사이클 35·36).
import { describe, expect, it } from 'vitest'
import { EXAMPLE_PROMPTS, MAX_PROMPT_CHARS, plannedRequests, type JobForm } from './llm'

describe('예시 질문', () => {
  it('짧은 답, 긴 답, 요약 셋이고 길이 한도 안이다', () => {
    expect(EXAMPLE_PROMPTS).toHaveLength(3)
    for (const prompt of EXAMPLE_PROMPTS) {
      expect(prompt.trim()).not.toBe('')
      expect(prompt.length).toBeLessThanOrEqual(MAX_PROMPT_CHARS)
    }
  })
})

describe('예상 요청 수', () => {
  it('모델 × 질문 × 반복으로 센다. 빈 질문은 뺀다', () => {
    const form = { modelIds: [1, 2], prompts: [...EXAMPLE_PROMPTS, ''], repeat: '2' } as unknown as JobForm
    const models = [
      { id: 1, external: false },
      { id: 2, external: false },
    ] as never
    expect(plannedRequests(form, models)).toBe(2 * 3 * 2)
  })
})

describe('예상 시간 글자와 입력', () => {
  it('1분 미만은 초, 그 이상은 분으로 짧게 보인다', async () => {
    const { estimateText } = await import('./llm')
    expect(estimateText(0.2)).toBe('약 1초')
    expect(estimateText(30)).toBe('약 30초')
    expect(estimateText(120)).toBe('약 2분')
    expect(estimateText(59.6)).toBe('약 1분')
  })
  it('고른 모델과 질문이 있을 때만 입력을 만든다', async () => {
    const { estimateBody } = await import('./llm')
    const models = [{ id: 1, external: false }, { id: 2, external: false }] as never
    const form = { modelIds: [1], prompts: ['a', '', 'b'], repeat: '2' } as unknown as JobForm
    expect(estimateBody(form, models)).toEqual({ model_ids: [1], prompts: 2, repeat: 2 })
    expect(estimateBody({ ...form, modelIds: [] }, models)).toBeNull()
    expect(estimateBody({ ...form, prompts: ['', ''] }, models)).toBeNull()
  })
})
