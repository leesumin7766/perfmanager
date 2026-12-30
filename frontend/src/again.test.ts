// 다시 측정(30단계 사이클 11): 종류마다 채우는 값, 지워진 것 빼기, 저장하지 않은 값은 비우기.
import { describe, expect, it } from 'vitest'
import type { Device, LlmModel, RunInfo } from './api'
import { autoRunName, againPlanOf, conditionKey, conditionLabel, durationText, jobFormOf, loadFormOf, timeChoiceFor } from './again'
import { EMPTY_LOAD_FORM } from './load'
import type { JobForm } from './llm'
import { parseRoute, routeHref } from './route'

const devices = [
  { id: 1, name: '이 PC', kind: 'windows' },
  { id: 2, name: 'DB 서버', kind: 'linux' },
] as unknown as Device[]
const models = [{ id: 7, name: '모델 A' }] as unknown as LlmModel[]
const EMPTY_JOB_FORM_FOR_TEST: JobForm = { modelIds: [], prompts: [''], repeat: '1', maxTokens: '', temperature: '', timeoutSec: '300', allowExternal: false, apiKeys: {} }

// 측정 정보의 기본형. 종류마다 job과 duration을 바꿔 쓴다.
const runOf = (patch: Partial<RunInfo>): RunInfo =>
  ({
    id: 5,
    project_id: 3,
    name: '예전 측정',
    status: 'completed',
    started_at: null,
    ended_at: null,
    interval_sec: 2,
    duration_sec: null,
    has_devices: true,
    stopping: false,
    last_error: null,
    targets: [
      { name: '이 PC', device_id: 1, kind: 'windows', status: 'completed' },
      { name: 'perfmanager', device_id: null, kind: 'self', status: 'completed' },
    ],
    job: null,
    ...patch,
  }) as unknown as RunInfo

describe('장비만 측정', () => {
  it('장비와 간격, 직접 종료를 채운다. 지워진 장비는 뺀다', () => {
    const run = runOf({
      duration_sec: 300,
      targets: [
        { name: '이 PC', device_id: 1, kind: 'windows', status: 'completed' },
        { name: '옛 서버', device_id: 9, kind: 'linux', status: 'completed' },
      ] as RunInfo['targets'],
    })
    const plan = againPlanOf(run, devices, models)
    expect(plan.kind).toBe('none')
    expect(plan.deviceIds).toEqual([1])
    expect(plan.dropped).toEqual(['옛 서버'])
    expect(plan.intervalText).toBe('2')
    expect(plan.timed).toBe(true)
    expect(plan.minutes).toBe('5')
    expect(plan.seconds).toBe('0')
    expect(plan.load).toBeNull()
    expect(plan.llm).toBeNull()
  })
  it('직접 종료로 끝난 측정은 시간을 지정하지 않는다', () => {
    const plan = againPlanOf(runOf({ duration_sec: null }), devices, models)
    expect(plan.timed).toBe(false)
    expect(plan.minutes).toBeNull()
  })
})

describe('부하 측정', () => {
  it('주소로 시작한 k6는 주소, 접속자, 쉬는 시간과 변수 이름, 가리기를 채운다', () => {
    const plan = againPlanOf(
      runOf({
        job: {
          type: 'load',
          tool: 'k6',
          tool_path: 'C:\\tools\\k6\\k6.exe',
          script_path: undefined,
          target_name: 'app.test',
          variables: ['BASE', 'TOKEN'],
          visible_variables: ['BASE'],
          simple: { url: 'http://app.test/x', users: 20, duration_sec: 60, think_sec: 0.5 },
        },
      }),
      devices,
      models,
    )
    expect(plan.kind).toBe('load')
    expect(plan.load).toEqual({
      tool: 'k6',
      toolPath: 'C:\\tools\\k6\\k6.exe',
      scriptPath: '',
      useFile: false,
      simple: { url: 'http://app.test/x', users: '20', seconds: '60', think: '0.5', rest: '10', method: 'GET', bodyKind: 'json', body: '', bodyLost: false },
      targetName: 'app.test',
      variables: [
        { name: 'BASE', hide: false },
        { name: 'TOKEN', hide: true },
      ],
    })
  })
  it('시나리오 파일로 시작한 JMeter는 파일 방식이고 주소는 비운다', () => {
    const plan = againPlanOf(
      runOf({
        duration_sec: 120,
        job: { type: 'load', tool: 'jmeter', tool_path: 'C:\\jm', script_path: 'D:\\plan.jmx', variables: [], visible_variables: [] },
      }),
      devices,
      models,
    )
    expect(plan.load?.tool).toBe('jmeter')
    expect(plan.load?.useFile).toBe(true)
    expect(plan.load?.scriptPath).toBe('D:\\plan.jmx')
    expect(plan.load?.simple).toEqual({ url: '', users: '10', seconds: '60', think: '1', rest: '10', method: 'GET', bodyKind: 'json', body: '' }) // 주소 칸은 기본값으로 둔다
    expect(plan.timed).toBe(true)
  })
  it('값은 저장하지 않으므로 채운 양식의 변수 값과 확인란은 비어 있다', () => {
    const base = EMPTY_LOAD_FORM
    const plan = againPlanOf(
      runOf({
        job: { type: 'load', tool: 'k6', tool_path: 'C:\\k6.exe', script_path: 'D:\\main.js', variables: ['TOKEN'], visible_variables: [] },
      }),
      devices,
      models,
    )
    const form = loadFormOf(base, plan.load!)
    expect(form.confirmed).toBe(false)
    expect(form.variables).toHaveLength(1)
    expect(form.variables[0]).toMatchObject({ name: 'TOKEN', value: '', hide: true })
    expect(form.paths.k6).toEqual({ toolPath: 'C:\\k6.exe', scriptPath: 'D:\\main.js' })
    expect(form.useFile.k6).toBe(true)
  })
})

describe('LLM 응답 비교', () => {
  it('모델은 지금 있는 것만, 질문과 고급 값은 그대로 채운다. API 키와 외부 서버 확인은 비운다', () => {
    const plan = againPlanOf(
      runOf({
        job: {
          type: 'llm',
          model_ids: [7, 8],
          models: [
            { id: 7, name: '모델 A', api: 'x', base_url: '', model: 'a', external: false },
            { id: 8, name: '옛 모델', api: 'x', base_url: '', model: 'b', external: true },
          ],
          prompts: ['첫 질문', '둘째 질문'],
          repeat: 3,
          max_tokens: 512,
          temperature: null,
          timeout_sec: 120,
          allow_external: true,
        },
      }),
      devices,
      models,
    )
    expect(plan.kind).toBe('llm')
    expect(plan.llm).toEqual({ modelIds: [7], prompts: ['첫 질문', '둘째 질문'], repeat: '3', maxTokens: '512', temperature: '', timeoutSec: '120' })
    expect(plan.dropped).toEqual(['옛 모델'])
    const form = jobFormOf(EMPTY_JOB_FORM_FOR_TEST, plan.llm!)
    expect(form.apiKeys).toEqual({})
    expect(form.allowExternal).toBe(false)
    expect(form.modelIds).toEqual([7])
  })
})

describe('시간 칸 고르기', () => {
  it('선택지와 맞으면 그 값, 아니면 직접 입력', () => {
    expect(timeChoiceFor('5', '0')).toBe('5')
    expect(timeChoiceFor('60', '0')).toBe('60')
    expect(timeChoiceFor('7', '30')).toBe('custom')
    expect(timeChoiceFor(null, null)).toBe('custom')
  })
})

describe('주소로 연결', () => {
  it('다시 측정 주소를 읽고 쓴다. 칸을 닫으면 측정 번호를 뗀다', () => {
    expect(parseRoute('#/projects/3?again=5')).toEqual({ name: 'project', id: 3, again: 5 })
    expect(parseRoute('#/projects/3?tab=runs&again=5')).toEqual({ name: 'project', id: 3, tab: 'runs', again: 5 })
    expect(routeHref({ name: 'project', id: 3, again: 5 })).toBe('#/projects/3?again=5')
    expect(routeHref({ name: 'project', id: 3 })).toBe('#/projects/3')
    expect(parseRoute('#/projects/3?again=abc')).toEqual({ name: 'project', id: 3 })
  })
})

describe('접속 정보가 없는 장비', () => {
  it('고르지 않고, 뺀 이름을 알린다', () => {
    const setup = [{ id: 2, name: 'DB 서버', kind: 'linux', host: null, username: null, key_path: null }] as unknown as Device[]
    const plan = againPlanOf(
      runOf({
        targets: [
          { name: '이 PC', device_id: 1, kind: 'windows', status: 'completed' },
          { name: 'DB 서버', device_id: 2, kind: 'linux', status: 'completed' },
        ] as RunInfo['targets'],
      }),
      [...devices.slice(0, 1), ...setup],
      models,
    )
    expect(plan.deviceIds).toEqual([1])
    expect(plan.dropped).toEqual(['DB 서버'])
  })
})

describe('최근 조건과 자동 측정 이름', () => {
  it('조건이 같으면 이름과 시각을 뺀 나머지가 같다', () => {
    const a = againPlanOf(runOf({ duration_sec: 300 }), devices, models)
    const b = againPlanOf(runOf({ name: '다른 이름', duration_sec: 300, id: 9 }), devices, models)
    expect(conditionKey(a)).toBe(conditionKey(b))
    expect(conditionKey(againPlanOf(runOf({ duration_sec: 60 }), devices, models))).not.toBe(conditionKey(a))
  })
  it('장비만과 부하의 한 줄 글자', () => {
    expect(conditionLabel(againPlanOf(runOf({ duration_sec: 300 }), devices, models))).toBe('장비 1대 · 5분')
    const load = againPlanOf(
      runOf({
        job: {
          type: 'load',
          tool: 'k6',
          tool_path: 'C:\\k6.exe',
          variables: [],
          visible_variables: [],
          simple: { url: 'https://example.com/x', users: 50, duration_sec: 60, think_sec: 0 },
        },
      }),
      devices,
      models,
    )
    expect(conditionLabel(load)).toBe('k6 · example.com · 접속자 50명 · 1분')
  })
  it('자동 이름: 장비만은 이 PC 외 n대와 시간, 시나리오는 파일 이름, 뒤에 시각', () => {
    const now = new Date(2026, 11, 30, 21, 30)
    const base = { load: null, modelCount: 0, timed: false, minutes: '0', seconds: '0' }
    expect(autoRunName({ ...base, kind: 'none', deviceNames: ['이 PC', 'DB 서버'], timed: true, minutes: '5', seconds: '0' }, now)).toBe('이 PC 외 1대 5분 21:30')
    expect(autoRunName({ ...base, kind: 'llm', deviceNames: [], modelCount: 2 }, now)).toBe('모델 2개 비교 21:30')
    expect(durationText(90)).toBe('1분 30초')
    expect(durationText(30)).toBe('30초')
  })
})

describe('여러 접속자 수의 자동 이름', () => {
  it('접속자 수가 여러 개면 이름에서 뺀다(서버가 측정마다 "N명"을 붙인다)', () => {
    const load = { ...EMPTY_LOAD_FORM, simple: { ...EMPTY_LOAD_FORM.simple, url: 'http://127.0.0.1:8080/x', users: '5, 10, 20', seconds: '5' } }
    expect(autoRunName({ kind: 'load', deviceNames: [], load, modelCount: 0, timed: false, minutes: '0', seconds: '0' }, new Date(2026, 11, 30, 22, 34))).toBe('127.0.0.1 5초 22:34')
    const single = { ...load, simple: { ...load.simple, users: '5' } }
    expect(autoRunName({ kind: 'load', deviceNames: [], load: single, modelCount: 0, timed: false, minutes: '0', seconds: '0' }, new Date(2026, 11, 30, 22, 34))).toBe('127.0.0.1 5명 5초 22:34')
  })
  it('비어 있는 칸은 이름에서 뺀다. 주소만 있으면 주소와 시각만 남는다', () => {
    const load = { ...EMPTY_LOAD_FORM, simple: { ...EMPTY_LOAD_FORM.simple, url: 'http://127.0.0.1', users: '', seconds: '' } }
    expect(autoRunName({ kind: 'load', deviceNames: [], load, modelCount: 0, timed: false, minutes: '0', seconds: '0' }, new Date(2026, 11, 30, 1, 46))).toBe('127.0.0.1 01:46')
    const none = { ...EMPTY_LOAD_FORM, simple: { ...EMPTY_LOAD_FORM.simple, url: '', users: '', seconds: '' } }
    expect(autoRunName({ kind: 'load', deviceNames: [], load: none, modelCount: 0, timed: false, minutes: '0', seconds: '0' }, new Date(2026, 11, 30, 1, 46))).toBe('부하 01:46')
  })
})
