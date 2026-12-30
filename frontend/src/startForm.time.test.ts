// 측정 시간 칸(사이클 4): 종류마다 묻는 방식, 보내는 조건, 요약 글자.
import { describe, expect, it } from 'vitest'
import { addressSummaryLine, sendsDuration, summaryLine, TIME_OPTIONS, timeModeOf } from './startForm'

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
