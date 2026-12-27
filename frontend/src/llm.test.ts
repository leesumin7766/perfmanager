import { describe, expect, it } from 'vitest'
import type { LlmAnswer, LlmModel } from './api'
import {
  addressPlaceholder,
  answerNote,
  answerStatusText,
  bestCells,
  bestIndexes,
  buildJobBody,
  intIn,
  missingAnswerText,
  plannedRequests,
  pruneForm,
  checkMessage,
  comparisonRows,
  groupAnswers,
  needsConsent,
  progressOf,
  requestCount,
  requestSpans,
  validateJobForm,
  type JobForm,
  type StatsTarget,
} from './llm'

const model = (id: number, overrides: Partial<LlmModel> = {}): LlmModel => ({
  id,
  project_id: 1,
  name: `모델${id}`,
  api: 'ollama',
  base_url: 'http://localhost:11434',
  model: 'llama3',
  needs_key: false,
  external: false,
  created_at: '2026-12-27 10:00:00',
  ...overrides,
})

const answer = (target: string, prompt: number, repeat: number, status: LlmAnswer['status'], extra: Partial<LlmAnswer> = {}): LlmAnswer => ({
  target,
  prompt_index: prompt,
  repeat_index: repeat,
  status,
  error: null,
  text: '답',
  started_at: '2026-12-27 10:00:01',
  metrics: null,
  ...extra,
})

const form = (overrides: Partial<JobForm> = {}): JobForm => ({
  modelIds: [1],
  prompts: ['질문 하나'],
  repeat: '1',
  maxTokens: '',
  temperature: '',
  timeoutSec: '300',
  allowExternal: false,
  apiKeys: {},
  ...overrides,
})

describe('요청 수', () => {
  it('모델 × 질문 × 반복', () => {
    expect(requestCount(2, 3, 4)).toBe(24)
    expect(requestCount(1, 1, 1)).toBe(1)
  })
})

describe('가장 좋은 값 고르기', () => {
  it('낮은 것이 좋은 지표', () => {
    expect(bestIndexes([3.2, 1.5, 2.0], 'lower')).toEqual([1])
  })
  it('높은 것이 좋은 지표', () => {
    expect(bestIndexes([3.2, 1.5, 2.0], 'higher')).toEqual([0])
  })
  it('같은 값이면 모두 고른다', () => {
    expect(bestIndexes([2, 1, 1], 'lower')).toEqual([1, 2])
    expect(bestIndexes([5, 5], 'higher')).toEqual([0, 1])
  })
  it('빈 값은 무시한다', () => {
    expect(bestIndexes([null, 4, undefined, 2], 'lower')).toEqual([3])
  })
  it('빈 값만 있거나 값이 하나뿐이면 아무것도 고르지 않는다', () => {
    expect(bestIndexes([], 'lower')).toEqual([])
    expect(bestIndexes([null, null], 'higher')).toEqual([])
    expect(bestIndexes([7, null], 'higher')).toEqual([])
  })
  it('열마다 방향이 다르고 출력 토큰은 고르지 않는다', () => {
    const rows = [
      { name: 'A', completed: 1, total: 1, firstAvg: 0.5, firstP95: 0.6, totalAvg: 2, totalP95: 2.2, tokensAvg: 10, outputAvg: 99, loadMax: 1 },
      { name: 'B', completed: 1, total: 1, firstAvg: 0.2, firstP95: 0.3, totalAvg: 3, totalP95: 3.3, tokensAvg: 20, outputAvg: 1, loadMax: 1 },
    ]
    const best = bestCells(rows)
    expect(best.firstAvg).toEqual([false, true]) // 첫 글자는 빠른 쪽
    expect(best.tokensAvg).toEqual([false, true]) // 생성 속도는 빠른 쪽
    expect(best.outputAvg).toEqual([false, false]) // 출력 토큰은 판단하지 않는다
    expect(best.loadMax).toEqual([true, true]) // 같은 값이면 모두
  })
})

describe('답변 묶기와 진행', () => {
  it('질문과 반복이 같은 답변을 한 묶음으로, 순서는 질문과 반복', () => {
    const groups = groupAnswers([
      answer('A', 2, 1, 'completed'),
      answer('B', 1, 1, 'failed'),
      answer('A', 1, 1, 'completed'),
      answer('B', 2, 1, 'completed'),
    ])
    expect(groups.map((g) => [g.promptIndex, g.repeatIndex, g.answers.length])).toEqual([[1, 1, 2], [2, 1, 2]])
    expect(groups[0].answers.map((a) => a.target)).toEqual(['B', 'A'])
  })
  it('진행: 끝난 요청과 모델별 완료와 실패', () => {
    const p = progressOf([answer('A', 1, 1, 'completed'), answer('B', 1, 1, 'failed'), answer('A', 2, 1, 'cancelled')], ['A', 'B', 'C'])
    expect(p.finished).toBe(3)
    expect(p.completed).toBe(1)
    expect(p.failed).toBe(1)
    expect(p.byModel).toEqual({ A: { completed: 1, failed: 0 }, B: { completed: 0, failed: 1 }, C: { completed: 0, failed: 0 } })
  })
  it('상태 문장과 안내', () => {
    expect(answerStatusText(answer('A', 1, 1, 'completed'))).toBe('완료')
    expect(answerStatusText(answer('A', 1, 1, 'cancelled'))).toBe('중단')
    expect(answerNote(answer('A', 1, 1, 'cancelled'))).toBe('측정을 끝내 중단했습니다. 받은 데까지만 표시합니다.')
    expect(answerNote(answer('A', 1, 1, 'failed', { error: '연결이 끊겼습니다' }))).toBe('연결이 끊겼습니다')
    expect(answerNote(answer('A', 1, 1, 'completed'))).toBeNull()
  })
})

describe('요청 구간', () => {
  it('완료한 답변만, 시작 시각부터 llm_total_sec만큼', () => {
    const spans = requestSpans([
      answer('A', 1, 1, 'completed', { started_at: '2026-12-27 10:00:01', metrics: { llm_total_sec: 2.5 } }),
      answer('B', 1, 1, 'failed', { started_at: '2026-12-27 10:00:01' }),
      answer('A', 2, 1, 'cancelled', { started_at: '2026-12-27 10:00:05' }),
      answer('A', 3, 1, 'completed', { started_at: 'bad', metrics: { llm_total_sec: 1 } }),
    ])
    expect(spans).toHaveLength(1)
    expect(spans[0].target).toBe('A')
    expect(spans[0].end - spans[0].start).toBeCloseTo(2.5, 6)
  })
})

describe('비교 표 행', () => {
  const stats: StatsTarget[] = [
    {
      name: 'A',
      metrics: {
        llm_first_token_sec: { count: 2, avg: 0.3, max: 0.4, p95: 0.39 },
        llm_total_sec: { count: 1, avg: 2, max: 2, p95: 2 },
        llm_tokens_per_sec: { count: 2, avg: 12, max: 13, p95: 12.9 },
        llm_load_sec: { count: 1, avg: 0.5, max: 0.5, p95: 0.5 },
      },
    },
  ]
  it('값은 서버 통계 그대로, 답변이 하나뿐이면 95백분위는 없음', () => {
    const [row] = comparisonRows(['A'], stats, [answer('A', 1, 1, 'completed')], 2)
    expect(row.firstAvg).toBe(0.3)
    expect(row.firstP95).toBe(0.39)
    expect(row.totalP95).toBeNull()
    expect(row.loadMax).toBe(0.5)
    expect(row.completed).toBe(1)
    expect(row.total).toBe(2)
  })
  it('통계가 없는 모델은 빈 값', () => {
    const [row] = comparisonRows(['없음'], stats, [], 1)
    expect(row.firstAvg).toBeNull()
    expect(row.completed).toBe(0)
  })
})

describe('외부 서버 확인', () => {
  it('고른 모델 중 외부 주소가 있을 때만 확인이 필요하다', () => {
    expect(needsConsent([model(1), model(2)])).toBe(false)
    expect(needsConsent([model(1), model(2, { external: true })])).toBe(true)
  })
  it('확인하지 않으면 시작할 수 없다는 문장', () => {
    const external = model(1, { external: true })
    expect(validateJobForm(form({ modelIds: [1] }), [external])).toBe('외부 서버로 질문을 보내도 된다는 확인이 필요합니다.')
    expect(validateJobForm(form({ modelIds: [1], allowExternal: true }), [external])).toBeNull()
  })
  it('모델을 바꾸면 확인도 다시 필요하다(확인이 꺼진 상태에서 외부 모델을 고르면 막힌다)', () => {
    const local = model(1)
    const external = model(2, { external: true })
    expect(validateJobForm(form({ modelIds: [1, 2], allowExternal: false }), [local, external])).not.toBeNull()
  })
})

describe('작업 입력 검사', () => {
  const models = [model(1), model(2, { needs_key: true })]
  it('질문이 없거나 20개를 넘으면 막는다', () => {
    expect(validateJobForm(form({ prompts: ['  '] }), models)).toMatch(/질문은 1개부터 20개까지/)
    expect(validateJobForm(form({ prompts: Array.from({ length: 21 }, () => 'q') }), models)).toMatch(/20개까지/)
  })
  it('질문 글자 수 한도', () => {
    expect(validateJobForm(form({ prompts: ['가'.repeat(20001)] }), models)).toMatch(/20,000자/)
  })
  it('반복, 제한 시간, 토큰, temperature 범위', () => {
    expect(validateJobForm(form({ repeat: '21' }), models)).toMatch(/반복 횟수/)
    expect(validateJobForm(form({ timeoutSec: '5' }), models)).toMatch(/제한 시간/)
    expect(validateJobForm(form({ maxTokens: '0' }), models)).toMatch(/최대 출력 토큰/)
    expect(validateJobForm(form({ temperature: '2.5' }), models)).toMatch(/temperature/)
    expect(validateJobForm(form({ maxTokens: '', temperature: '' }), models)).toBeNull()
  })
  it('키가 필요한 모델은 키가 있어야 하고 공백 없는 ASCII여야 한다', () => {
    expect(validateJobForm(form({ modelIds: [2] }), models)).toMatch(/API 키를 입력하세요/)
    expect(validateJobForm(form({ modelIds: [2], apiKeys: { 2: 'sk 공백' } }), models)).toMatch(/공백 없는/)
    expect(validateJobForm(form({ modelIds: [2], apiKeys: { 2: 'sk-ok-1' } }), models)).toBeNull()
  })
  it('모델을 고르지 않으면 막는다', () => {
    expect(validateJobForm(form({ modelIds: [] }), models)).toMatch(/모델을 하나 이상/)
  })
})

describe('요청 본문', () => {
  const models = [model(1), model(2, { needs_key: true })]
  it('빈 선택 항목은 본문에 들어가지 않는다', () => {
    const body = buildJobBody(form({ modelIds: [1], prompts: ['  질문  ', ''], maxTokens: '', temperature: '' }), models)
    expect(body).toEqual({
      type: 'llm',
      model_ids: [1],
      prompts: ['질문'],
      repeat: 1,
      timeout_sec: 300,
      allow_external: false,
    })
    expect('max_tokens' in body).toBe(false)
    expect('temperature' in body).toBe(false)
    expect('api_keys' in body).toBe(false)
  })
  it('값이 있으면 넣고, 키는 고른 키 필요 모델의 것만 넣는다', () => {
    const body = buildJobBody(form({ modelIds: [1, 2], maxTokens: '64', temperature: '0.2', apiKeys: { 1: 'x', 2: 'sk-2' } }), models)
    expect(body.max_tokens).toBe(64)
    expect(body.temperature).toBe(0.2)
    expect(body.api_keys).toEqual({ '2': 'sk-2' })
  })
  it('키가 빈 칸뿐이면 api_keys가 없다', () => {
    const body = buildJobBody(form({ modelIds: [2], apiKeys: { 2: '  ' } }), models)
    expect('api_keys' in body).toBe(false)
  })
})

describe('연결 확인 문장과 주소 예시', () => {
  it('네 가지 결과', () => {
    expect(checkMessage({ ok: true, model_found: true }, null)).toBe('연결됨. 모델을 찾았습니다.')
    expect(checkMessage({ ok: true, model_found: false }, null)).toBe('연결됐지만 모델을 찾지 못함. 모델 이름을 확인하세요.')
    expect(checkMessage({ ok: true, model_found: null }, null)).toBe('연결됐지만 모델 목록을 확인하지 못함.')
    expect(checkMessage(null, '서버에 연결하지 못했습니다: 거부됨')).toBe('실패: 서버에 연결하지 못했습니다: 거부됨')
  })
  it('종류에 따른 주소 예시', () => {
    expect(addressPlaceholder('ollama')).toBe('http://localhost:11434')
    expect(addressPlaceholder('openai')).toBe('http://localhost:8080/v1')
  })
})

describe('선택이 바뀌면 외부 서버 확인을 푼다', () => {
  it('모델이나 질문이 바뀌면 확인이 풀리고, 그대로면 유지된다', async () => {
    const { changeModels, changePrompts } = await import('./llm')
    const base = form({ modelIds: [1], allowExternal: true })
    expect(changeModels(base, [1, 2]).allowExternal).toBe(false)
    expect(changeModels(base, [1]).allowExternal).toBe(true)
    expect(changePrompts(base, ['새 질문']).allowExternal).toBe(false)
  })
  it('투명도 색', async () => {
    const { withAlpha } = await import('./llm')
    expect(withAlpha('#0072B2', 0.2)).toBe('rgba(0, 114, 178, 0.2)')
  })
})

describe('목록에서 사라진 모델', () => {
  const models = [model(1), model(2, { external: true })]
  it('고른 모델이 목록에서 사라지면 뺀다', () => {
    const pruned = pruneForm(form({ modelIds: [1, 9] }), models)
    expect(pruned.modelIds).toEqual([1])
  })
  it('목록에 있는 모델이 그대로면 같은 객체를 돌려준다', () => {
    const base = form({ modelIds: [1] })
    expect(pruneForm(base, models)).toBe(base)
  })
  it('뺀 뒤 외부 서버 확인을 푼다', () => {
    const pruned = pruneForm(form({ modelIds: [1, 9], allowExternal: true }), models)
    expect(pruned.allowExternal).toBe(false)
  })
  it('요청 수는 화면에 있는 모델만 센다', () => {
    expect(plannedRequests(form({ modelIds: [1, 9], prompts: ['질문'], repeat: '2' }), models)).toBe(2)
  })
  it('검사에서 없어진 모델 오류를 내지 않고 남은 모델로 통과한다', () => {
    expect(validateJobForm(form({ modelIds: [1, 9] }), models)).toBeNull()
  })
  it('남은 모델이 하나도 없으면 모델을 고르라고 한다', () => {
    expect(validateJobForm(form({ modelIds: [9] }), models)).toMatch(/모델을 하나 이상/)
  })
  it('요청 본문에는 있는 모델만 넣는다', () => {
    expect(buildJobBody(form({ modelIds: [1, 9] }), models).model_ids).toEqual([1])
  })
})

describe('글자로 든 숫자 칸', () => {
  it('지우면 빈 글자로 들고, 검사에서 숫자가 아니라고 막는다', () => {
    expect(intIn('', 1, 20)).toBeNull()
    expect(intIn('  ', 1, 20)).toBeNull()
    expect(intIn('7', 1, 20)).toBe(7)
    expect(intIn('21', 1, 20)).toBeNull()
    expect(intIn('1.5', 1, 20)).toBeNull()
  })
  it('빈 반복 횟수와 제한 시간은 검사에서 막힌다', () => {
    expect(validateJobForm(form({ repeat: '' }), [model(1)])).toMatch(/반복 횟수/)
    expect(validateJobForm(form({ timeoutSec: '' }), [model(1)])).toMatch(/제한 시간/)
  })
  it('요청 본문은 숫자로 바꿔 보낸다', () => {
    const body = buildJobBody(form({ repeat: '3', timeoutSec: '600' }), [model(1)])
    expect(body.repeat).toBe(3)
    expect(body.timeout_sec).toBe(600)
  })
  it('요청 수는 반복이 잘못되면 대시로 보인다', () => {
    expect(plannedRequests(form({ repeat: '' }), [model(1)])).toBeNull()
  })
})

describe('답변이 없는 칸의 문장', () => {
  it('연속 실패로 중단한 모델만 그렇게 쓴다', () => {
    const halted = { status: 'failed', error: '연속 3번 실패해서 이 모델은 멈췄습니다.' }
    expect(missingAnswerText(false, halted)).toBe('보내지 않았습니다(연속 실패로 중단한 모델).')
  })
  it('측정이 끝났는데 연속 실패가 아니면 측정이 먼저 끝났다고 쓴다', () => {
    expect(missingAnswerText(false, { status: 'completed', error: null })).toBe('측정이 먼저 끝나 보내지 않았습니다.')
    expect(missingAnswerText(false, { status: 'failed', error: '연결 실패' })).toBe('측정이 먼저 끝나 보내지 않았습니다.')
    expect(missingAnswerText(false, undefined)).toBe('측정이 먼저 끝나 보내지 않았습니다.')
  })
  it('진행 중이면 아직 받지 않았다고 쓴다', () => {
    expect(missingAnswerText(true, { status: 'running', error: null })).toBe('아직 받지 않았습니다.')
    expect(missingAnswerText(true, { status: 'failed', error: '연속 3번 실패' })).toBe('보내지 않았습니다(연속 실패로 중단한 모델).')
  })
})

describe('요청 구간이 겹치지 않는다', () => {
  const at = (sec: number) => `2026-12-27 10:00:${String(sec).padStart(2, '0')}`
  const done = (target: string, sec: number, total: number) =>
    answer(target, 1, 1, 'completed', { started_at: at(sec), metrics: { llm_total_sec: total } })
  it('뒤 구간이 시작하면 앞 구간을 거기서 자른다', () => {
    const spans = requestSpans([done('A', 0, 3), done('B', 2, 2)])
    expect(spans.map((s) => [s.target, s.end - s.start])).toEqual([
      ['A', 2],
      ['B', 2],
    ])
    expect(spans[0].end).toBe(spans[1].start)
  })
  it('질문 순서가 아니라 시작 순서로 놓는다', () => {
    const spans = requestSpans([done('B', 2, 2), done('A', 0, 3)])
    expect(spans.map((s) => s.target)).toEqual(['A', 'B'])
    expect(spans[0].end).toBe(spans[1].start)
  })
  it('시작이 같으면 짧은 구간을 두고 긴 구간은 그 뒤부터 그린다', () => {
    const spans = requestSpans([done('A', 0, 4), done('B', 0, 1)])
    expect(spans.map((s) => [s.target, s.end - s.start])).toEqual([
      ['B', 1],
      ['A', 3],
    ])
    expect(spans[1].start).toBe(spans[0].end)
  })
  it('시작과 끝이 같은 구간은 버린다', () => {
    const spans = requestSpans([done('A', 0, 2), done('B', 0, 2)])
    expect(spans.map((s) => s.target)).toEqual(['A'])
  })
  it('끝나기 전에 시작한 구간이 없으면 그대로 둔다', () => {
    const spans = requestSpans([done('A', 0, 1), done('B', 5, 1)])
    expect(spans.map((s) => [s.start, s.end])).toEqual([
      [spans[0].start, spans[0].start + 1],
      [spans[1].start, spans[1].start + 1],
    ])
  })
})
