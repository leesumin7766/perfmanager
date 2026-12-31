import { describe, expect, it } from 'vitest'
import type { Device, LlmModel, RunCreate, RunInfo } from './api'
import { againPlanOf } from './again'
import { IDLE_AFTER_LABEL, IDLE_BEFORE_LABEL, idleStageText, idleSum, parseIdle } from './idle'
import { buildRunBody, runProblems, type RunFormValues } from './runRequest'
import { fieldOfError } from './startForm'
import { seriesSummary, seriesSeconds } from './seriesRun'

const FORM: RunFormValues = { name: '유휴', intervalText: '1', timed: false, minutes: '5', seconds: '0' }
const LLM_JOB: RunCreate['job'] = { type: 'llm', model_ids: [1], prompts: ['질문'], repeat: 1, timeout_sec: 60, allow_external: false }

describe('유휴 칸 읽기', () => {
  it('빈 칸과 공백은 0이다', () => {
    expect(parseIdle('', IDLE_BEFORE_LABEL)).toEqual({ ok: true, value: 0 })
    expect(parseIdle('   ', IDLE_AFTER_LABEL)).toEqual({ ok: true, value: 0 })
  })

  it('정수 0부터 600까지만 받는다', () => {
    expect(parseIdle('0', IDLE_BEFORE_LABEL)).toEqual({ ok: true, value: 0 })
    expect(parseIdle('600', IDLE_BEFORE_LABEL)).toEqual({ ok: true, value: 600 })
    expect(parseIdle(' 30 ', IDLE_BEFORE_LABEL)).toEqual({ ok: true, value: 30 })
    for (const text of ['601', '-1', '1.5', 'abc', '1e2']) {
      const result = parseIdle(text, IDLE_BEFORE_LABEL)
      expect(result.ok).toBe(false)
      if (!result.ok) {
        expect(result.error).toBe('시작 전 유휴(초)은(는) 0초부터 600초까지 정수로 입력하세요.')
      }
    }
  })

  it('합계는 검사를 통과한 값만 더한다', () => {
    expect(idleSum('60', '30')).toBe(90)
    expect(idleSum('', '')).toBe(0)
    expect(idleSum('601', '5')).toBe(5)
  })
})

describe('진행 단계 글자', () => {
  it('시작 전과 종료 전을 남은 초와 함께 보인다', () => {
    expect(idleStageText({ phase: 'before', remaining_sec: 30 })).toBe('시작 전 유휴 · 남은 30초')
    expect(idleStageText({ phase: 'after', remaining_sec: 5 })).toBe('종료 전 유휴 · 남은 5초')
    expect(idleStageText(null)).toBeNull()
  })
})

describe('시작 요청', () => {
  it('유휴가 0이면 요청에 유휴 항목을 보내지 않는다', () => {
    const built = buildRunBody({ ...FORM, idleBeforeText: '0', idleAfterText: '' }, [], {}, LLM_JOB)
    expect(built.ok).toBe(true)
    if (built.ok) {
      expect(built.body).not.toHaveProperty('idle_before_sec')
      expect(built.body).not.toHaveProperty('idle_after_sec')
    }
  })

  it('유휴가 있으면 보내는 값에 넣는다', () => {
    const built = buildRunBody({ ...FORM, idleBeforeText: '60', idleAfterText: '30' }, [], {}, LLM_JOB)
    expect(built.ok).toBe(true)
    if (built.ok) {
      expect(built.body.idle_before_sec).toBe(60)
      expect(built.body.idle_after_sec).toBe(30)
    }
  })

  it('장비만 측정에서 유휴가 있으면 막는다', () => {
    expect(runProblems({ ...FORM, idleBeforeText: '5' }, 1, false)).toEqual(['유휴 시간은 부하나 LLM 측정에서만 쓸 수 있습니다.'])
  })

  it('측정 시간을 지정했으면 유휴와 함께 쓸 수 없다', () => {
    expect(runProblems({ ...FORM, timed: true, idleAfterText: '5' }, 0, true)).toEqual([
      '유휴 시간은 측정 시간 지정과 함께 쓸 수 없습니다.',
    ])
  })

  it('잘못된 유휴 칸은 칸의 문장으로 막는다', () => {
    expect(runProblems({ ...FORM, idleBeforeText: '700' }, 0, true)).toEqual(['시작 전 유휴(초)은(는) 0초부터 600초까지 정수로 입력하세요.'])
    expect(buildRunBody({ ...FORM, idleAfterText: 'x' }, [], {}, LLM_JOB)).toEqual({
      ok: false,
      error: '종료 전 유휴(초)은(는) 0초부터 600초까지 정수로 입력하세요.',
    })
  })
})

describe('오류 문장이 어느 칸에 붙는지', () => {
  it('두 유휴 칸을 찾는다', () => {
    expect(fieldOfError('시작 전 유휴(초)은(는) 0초부터 600초까지 정수로 입력하세요.')).toBe('idleBefore')
    expect(fieldOfError('종료 전 유휴(초)은(는) 0초부터 600초까지 정수로 입력하세요.')).toBe('idleAfter')
  })
})

describe('차례로 재기의 예상 시간', () => {
  it('측정마다 유휴를 더한다', () => {
    expect(seriesSeconds(2, 60, 10)).toBe(130)
    expect(seriesSeconds(2, 60, 10, 30)).toBe(190)
    expect(seriesSummary([10, 50], 60, 10, 30)).toBe('접속자 10, 50명 · 2번 · 약 3분 10초')
    expect(seriesSummary([10, 50], 60, 10)).toBe('접속자 10, 50명 · 2번 · 약 2분 10초')
  })
})

describe('다시 측정은 유휴 값을 채운다', () => {
  const devices = [{ id: 1, name: '이 PC', kind: 'windows' }] as unknown as Device[]
  const models = [{ id: 7, name: '모델 A' }] as unknown as LlmModel[]
  const base = {
    id: 5,
    project_id: 3,
    name: '예전 측정',
    status: 'completed',
    started_at: '2026-12-31 10:00:00',
    ended_at: '2026-12-31 10:01:00',
    interval_sec: 1,
    duration_sec: null,
    has_devices: true,
    stopping: false,
    last_error: null,
    targets: [{ name: '이 PC', device_id: 1, kind: 'windows', status: 'completed' }],
  }

  it('작업 전후 유휴 값을 칸으로 돌려준다', () => {
    const job = {
      type: 'llm',
      model_ids: [7],
      models: [{ id: 7, name: '모델 A', api: 'ollama', base_url: 'http://127.0.0.1:11434', model: 'm', external: false }],
      prompts: ['질문'],
      repeat: 1,
      timeout_sec: 60,
      allow_external: false,
      idle: { before_sec: 60, after_sec: 30, before: { start: '2026-12-31 10:00:00', end: '2026-12-31 10:01:00' } },
    }
    const plan = againPlanOf({ ...base, job } as unknown as RunInfo, devices, models)
    expect(plan.kind).toBe('llm')
    expect(plan.idleBefore).toBe(60)
    expect(plan.idleAfter).toBe(30)
  })

  it('유휴가 없던 측정은 0으로 채운다', () => {
    const plan = againPlanOf({ ...base, job: null } as unknown as RunInfo, devices, models)
    expect(plan.kind).toBe('none')
    expect(plan.idleBefore).toBe(0)
    expect(plan.idleAfter).toBe(0)
  })
})
