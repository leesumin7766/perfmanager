import { describe, expect, it } from 'vitest'
import type { StoredPlan } from '../api'
import { EMPTY_LOAD_FORM } from '../load'
import { formsFromPlan, needLines, promptText, startBody, startKind } from './plan'

const base: StoredPlan = {
  project_id: 1,
  name: '10분 기본 측정',
  interval_sec: 1,
  duration_sec: 600,
  devices: [{ id: 2, name: '웹 서버', kind: 'linux' }],
  job: null,
  needs: [],
  removed: [],
  created_at: '2026-12-29 10:00:00',
}

describe('시작 버튼', () => {
  it('필요한 것이 없으면 이대로 시작', () => {
    expect(startKind(base)).toBe('start')
    expect(startBody(base)).toEqual({ name: '10분 기본 측정', device_ids: [2], interval_sec: 1, duration_sec: 600 })
  })
  it('필요한 것이 하나라도 있으면 확인하고 시작, 본문은 없다', () => {
    const plan = { ...base, needs: [{ kind: 'password' as const, names: ['웹 서버'] }] }
    expect(startKind(plan)).toBe('confirm')
    expect(startBody(plan)).toBeNull()
  })
  it('부하 작업은 이대로 시작을 쓰지 않는다', () => {
    const plan: StoredPlan = {
      ...base,
      job: {
        type: 'load',
        tool: 'k6',
        tool_path: 'C:\\k6.exe',
        script_path: 'C:\\a.js',
        target_name: '주문',
        variables: { HOST: 'x', TOKEN: null },
        visible_variables: ['HOST'],
      },
    }
    expect(startBody(plan)).toBeNull()
  })
})

describe('카드에 적는 필요한 것', () => {
  it('종류와 이름을 적는다', () => {
    const plan = {
      ...base,
      needs: [
        { kind: 'password' as const, names: ['웹 서버', 'DB 서버'] },
        { kind: 'external' as const, names: ['외부 모델'] },
      ],
    }
    expect(needLines(plan)).toEqual(['비밀번호: 웹 서버, DB 서버', '외부 LLM 허용: 외부 모델'])
  })
})

describe('양식 채우기', () => {
  it('측정 이름, 시간, 장비를 채운다', () => {
    const forms = formsFromPlan(base, EMPTY_LOAD_FORM)
    expect(forms).toMatchObject({ name: '10분 기본 측정', timed: true, minutes: '10', seconds: '0', chosenIds: [2], jobKind: 'none' })
  })
  it('직접 종료면 시간 지정을 끈다', () => {
    expect(formsFromPlan({ ...base, duration_sec: null }, EMPTY_LOAD_FORM).timed).toBe(false)
  })
  it('LLM 작업의 모델과 질문을 채운다', () => {
    const plan: StoredPlan = {
      ...base,
      job: { type: 'llm', models: [{ id: 5, name: '로컬 모델' }], prompts: ['안녕'], repeat: 2, max_tokens: 100, temperature: 0.5, timeout_sec: 300 },
    }
    const forms = formsFromPlan(plan, EMPTY_LOAD_FORM)
    expect(forms.jobKind).toBe('llm')
    expect(forms.job).toMatchObject({ modelIds: [5], prompts: ['안녕'], repeat: '2', maxTokens: '100', temperature: '0.5' })
  })
  it('가리는 부하 변수는 값을 비우고 확인란을 푼다', () => {
    const plan: StoredPlan = {
      ...base,
      job: {
        type: 'load',
        tool: 'jmeter',
        tool_path: '/x',
        script_path: '/y.jmx',
        target_name: '주문',
        variables: { HOST: 'example.local', TOKEN: null },
        visible_variables: ['HOST'],
      },
    }
    const forms = formsFromPlan(plan, { ...EMPTY_LOAD_FORM, confirmed: true })
    expect(forms.load.tool).toBe('jmeter')
    expect(forms.load.confirmed).toBe(false)
    expect(forms.load.variables).toEqual([
      expect.objectContaining({ name: 'HOST', value: 'example.local', hide: false }),
      expect.objectContaining({ name: 'TOKEN', value: '', hide: true }),
    ])
  })
})

describe('AI에게 줄 문장', () => {
  it('주소, 방식, 채울 자리를 담는다', () => {
    const text = promptText('http://localhost:8000', 'setup')
    expect(text).toContain('http://localhost:8000/#/ai')
    expect(text).toContain('설정만 맡기기')
    expect(text).toContain('[여기에 측정하고 싶은 것을 적으세요]')
    expect(text).toContain('원격 브라우저')
  })
  it('모두 맡기기 방식을 고르면 그 방식을 적는다', () => {
    expect(promptText('http://localhost:8000', 'all')).toContain('모두 맡기기')
  })
})

import { requestFromForms, deletePlanIfSame, durationLabel, nothingToRun } from './plan'
import type { Device, LlmModel } from '../api'

const localModel: LlmModel = {
  id: 5,
  project_id: 1,
  name: '로컬 모델',
  api: 'ollama',
  base_url: 'http://localhost:11434',
  model: 'gemma3',
  needs_key: false,
  external: false,
  created_at: '2026-12-29 10:00:00',
}
const devices = [
  { id: 2, project_id: 1, name: '웹 서버', kind: 'linux', host: '10.0.0.2', port: 22, username: 'a', key_path: 'C:\\k', mem_total_bytes: null, created_at: '', is_vm: false, map_x: null, map_y: null },
  { id: 3, project_id: 1, name: 'DB 서버', kind: 'linux', host: '10.0.0.3', port: 22, username: 'a', key_path: 'C:\\k', mem_total_bytes: null, created_at: '', is_vm: true, map_x: null, map_y: null },
] as unknown as Device[]

describe('저장된 값이 양식을 거쳐 같은 요청으로 돌아온다', () => {
  it('작업 없음: 간격과 시간을 지킨다', () => {
    const plan: StoredPlan = { ...base, interval_sec: 2, duration_sec: 1200, devices: [{ id: 2, name: '웹 서버', kind: 'linux' }] }
    const built = requestFromForms(formsFromPlan(plan, EMPTY_LOAD_FORM), devices, [localModel])
    expect(built).toEqual({ ok: true, body: startBody(plan) })
  })
  it('LLM 작업: 모델, 질문, 반복, 제한을 지킨다', () => {
    const plan: StoredPlan = {
      ...base,
      interval_sec: 3,
      duration_sec: null,
      devices: [],
      job: { type: 'llm', models: [{ id: 5, name: '로컬 모델' }], prompts: ['안녕', '다시'], repeat: 2, max_tokens: 100, temperature: 0.5, timeout_sec: 300 },
    }
    const built = requestFromForms(formsFromPlan(plan, EMPTY_LOAD_FORM), devices, [localModel])
    expect(built.ok).toBe(true)
    expect(built.ok && built.body).toEqual(startBody(plan))
  })
  it('부하 작업: 보이는 값과 경로를 지키고, 가린 값은 사용자가 넣은 뒤 같다', () => {
    const plan: StoredPlan = {
      ...base,
      interval_sec: 1,
      duration_sec: 60,
      devices: [],
      job: { type: 'load', tool: 'k6', tool_path: 'C:\\tools\\k6.exe', script_path: 'C:\\t\\order.js', target_name: '주문 API', variables: { HOST: 'shop.example.local', TOKEN: null }, visible_variables: ['HOST'] },
    }
    const forms = formsFromPlan(plan, EMPTY_LOAD_FORM)
    // 사용자가 가린 값을 넣고 확인란을 누른다
    forms.load = { ...forms.load, confirmed: true, variables: forms.load.variables.map((v) => (v.name === 'TOKEN' ? { ...v, value: '시험값' } : v)) }
    const built = requestFromForms(forms, devices, [localModel])
    expect(built.ok).toBe(true)
    if (!built.ok) return
    expect(built.body.interval_sec).toBe(1)
    expect(built.body.duration_sec).toBe(60)
    expect(built.body.job).toMatchObject({ type: 'load', tool: 'k6', tool_path: 'C:\\tools\\k6.exe', script_path: 'C:\\t\\order.js', visible_variables: ['HOST'] })
    expect(built.body.job && 'variables' in built.body.job && built.body.job.variables).toEqual({ HOST: 'shop.example.local', TOKEN: '시험값' })
  })
})

describe('준비된 측정 지우기와 카드 글', () => {
  it('같은 준비된 측정이면 지운다', async () => {
    const calls: string[] = []
    const client = {
      getPlan: async () => ({ created_at: 'A' }),
      deletePlan: async () => calls.push('delete'),
    }
    await deletePlanIfSame(client, 1, 'A')
    expect(calls).toEqual(['delete'])
  })
  it('그 사이에 새로 저장된 다른 준비된 측정은 지우지 않는다', async () => {
    const calls: string[] = []
    const client = {
      getPlan: async () => ({ created_at: 'B' }),
      deletePlan: async () => calls.push('delete'),
    }
    await deletePlanIfSame(client, 1, 'A')
    expect(calls).toEqual([])
  })
  it('시간 글', () => {
    expect(durationLabel(20)).toBe('20초')
    expect(durationLabel(600)).toBe('10분')
    expect(durationLabel(90)).toBe('1분 30초')
    expect(durationLabel(null)).toBe('직접 종료')
  })
  it('장비도 작업도 없으면 이유를 준다', () => {
    expect(nothingToRun({ ...base, devices: [], job: null })).toContain('측정할 장비와 작업이 없습니다')
    expect(nothingToRun(base)).toBeNull()
  })
})
