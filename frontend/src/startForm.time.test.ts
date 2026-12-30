// 측정 시간 칸(사이클 4): 종류마다 묻는 방식, 보내는 조건, 요약 글자.
import { describe, expect, it } from 'vitest'
import {
  addressSummaryLine,
  applyTimeChoice,
  CUSTOM_TIME,
  loadStartPrefs,
  restoreStartPrefs,
  saveStartPrefs,
  START_PREFS_KEY,
  sendsDuration,
  summaryLine,
  TIME_OPTIONS,
  timeModeOf,
} from './startForm'

describe('종류마다 측정 시간을 묻는 방식', () => {
  it('장비만은 직접 종료와 시간 지정', () => {
    expect(timeModeOf('none', false)).toBe('devices')
    expect(TIME_OPTIONS.devices.direct).toBe('직접 종료')
  })
  it('LLM은 답변이 끝날 때까지와 시간 지정', () => {
    expect(timeModeOf('llm', false)).toBe('llm')
    expect(TIME_OPTIONS.llm.direct).toBe('답변이 끝날 때까지')
  })
  it('부하 시나리오 파일은 시나리오가 끝날 때까지와 시간 지정', () => {
    expect(timeModeOf('load', false)).toBe('scenario')
    expect(TIME_OPTIONS.scenario.direct).toBe('시나리오가 끝날 때까지')
  })
  it('JMeter 주소 방식은 칸을 감춘다', () => {
    expect(timeModeOf('load', true)).toBe('hidden')
  })
})

describe('duration_sec을 보내는 조건', () => {
  it('주소 방식은 시간 지정을 골라 둬도 보내지 않는다', () => {
    expect(sendsDuration('hidden', true)).toBe(false)
  })
  it('칸이 보이고 시간 지정이면 보낸다', () => {
    expect(sendsDuration('devices', true)).toBe(true)
    expect(sendsDuration('scenario', true)).toBe(true)
    expect(sendsDuration('llm', true)).toBe(true)
  })
  it('직접 종료나 끝날 때까지면 보내지 않는다', () => {
    expect(sendsDuration('devices', false)).toBe(false)
    expect(sendsDuration('scenario', false)).toBe(false)
    expect(sendsDuration('llm', false)).toBe(false)
  })
})

describe('요약 글자', () => {
  it('시나리오와 LLM은 시간을 지정하지 않으면 끝날 때까지로 쓴다', () => {
    expect(summaryLine(1, false, '5', '0', TIME_OPTIONS.scenario.direct)).toBe('장비 1대 · 시나리오가 끝날 때까지')
    expect(summaryLine(0, false, '0', '0', TIME_OPTIONS.llm.direct)).toBe('답변이 끝날 때까지')
  })
  it('장비만은 기존 글자를 그대로 쓴다', () => {
    expect(summaryLine(2, false, '0', '0')).toBe('장비 2대 · 직접 종료')
    expect(summaryLine(2, true, '10', '0')).toBe('장비 2대 · 10분')
  })
  it('주소 방식은 장비, 접속자, 시간을 한 줄로 쓴다', () => {
    expect(addressSummaryLine(1, 10, 60)).toBe('장비 1대 · 접속자 10명 · 1분')
    expect(addressSummaryLine(0, 3, 90)).toBe('접속자 3명 · 1분 30초')
  })
});


function memory(initial: Record<string, string> = {}) {
  const data = new Map(Object.entries(initial))
  return {
    data,
    getItem: (key: string) => data.get(key) ?? null,
    setItem: (key: string, value: string) => void data.set(key, value),
  }
}

const SAVED = { timed: true, time: '30', minutes: '30', seconds: '0', intervalText: '2' }

describe('시간 빠른 고르기', () => {
  it('1분, 5분, 10분, 30분, 1시간을 분으로 바꾼다', () => {
    expect(applyTimeChoice('1', '7', '5')).toEqual({ minutes: '1', seconds: '0' })
    expect(applyTimeChoice('60', '0', '0')).toEqual({ minutes: '60', seconds: '0' })
  })
  it('직접 입력은 지금 값을 그대로 둔다', () => {
    expect(applyTimeChoice(CUSTOM_TIME, '7', '15')).toEqual({ minutes: '7', seconds: '15' })
  })
})

describe('기억하는 시작 설정', () => {
  it('저장한 값을 다시 읽는다', () => {
    const store = memory()
    saveStartPrefs(store, SAVED)
    expect(JSON.parse(store.data.get(START_PREFS_KEY) ?? '{}')).toEqual(SAVED)
    expect(loadStartPrefs(store)).toEqual(SAVED)
  })
  it('이름이나 비밀번호는 저장하지 않는다', () => {
    const store = memory()
    saveStartPrefs(store, { ...SAVED, name: '내 측정', password: 'secret' } as typeof SAVED)
    const raw = store.data.get(START_PREFS_KEY) ?? ''
    expect(raw).not.toContain('내 측정')
    expect(raw).not.toContain('secret')
  })
  it('맞지 않는 값은 버린다', () => {
    expect(restoreStartPrefs(null)).toBeNull()
    expect(restoreStartPrefs('{깨진 값')).toBeNull()
    expect(restoreStartPrefs('"문자열"')).toBeNull()
    expect(restoreStartPrefs(JSON.stringify({ ...SAVED, time: '999' }))).toBeNull()
    expect(restoreStartPrefs(JSON.stringify({ ...SAVED, timed: 'yes' }))).toBeNull()
  })
  it('저장소가 없거나 막혀도 던지지 않는다', () => {
    const throwing = {
      getItem: () => {
        throw new Error('denied')
      },
      setItem: () => {
        throw new Error('denied')
      },
    }
    expect(loadStartPrefs(throwing)).toBeNull()
    expect(loadStartPrefs(undefined)).toBeNull()
    expect(() => saveStartPrefs(throwing, SAVED)).not.toThrow()
  })
})
