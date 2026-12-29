// 24단계 2차: 지문 칸, 실패 때 비밀번호, 안내 지우기, 장비 이유 문장의 규칙 테스트.
import { describe, expect, it } from 'vitest'
import { deviceReasonText, fingerprintPasswordField, keepPasswordAfterFailure, sameNoticeContext, type NoticeContext } from './checkRules'

describe('지문 단계의 비밀번호 칸', () => {
  it('장비 탭에서는 지문이 나온 뒤 입력하는 중에도 칸이 남는다(값이 바뀌어도 사라지지 않는다)', () => {
    expect(fingerprintPasswordField(true, true, '')).toBe('input')
    expect(fingerprintPasswordField(true, true, 'a')).toBe('input')
  })

  it('맵에서는 칸을 또 만들지 않고, 비어 있을 때만 위 칸에 입력하라고 알린다', () => {
    expect(fingerprintPasswordField(true, false, '')).toBe('hint')
    expect(fingerprintPasswordField(true, false, 'a')).toBe('none')
  })

  it('비밀번호가 필요 없는 장비에는 칸도 알림도 없다', () => {
    expect(fingerprintPasswordField(false, true, '')).toBe('none')
    expect(fingerprintPasswordField(false, false, '')).toBe('none')
  })
})

describe('연결 확인이 실패했을 때 비밀번호', () => {
  it('저장된 키와 다른 서버(changed_host_key)만 지운다', () => {
    expect(keepPasswordAfterFailure('changed_host_key')).toBe(false)
  })

  it('지문 확인, 연결 안 됨, 틀린 비밀번호, 시간 초과, 서버 키 문제가 아닌 실패는 남긴다', () => {
    expect(keepPasswordAfterFailure('unknown_host_key')).toBe(true)
    expect(keepPasswordAfterFailure(null)).toBe(true)
    expect(keepPasswordAfterFailure('other_code')).toBe(true)
  })
})

describe('시작 안내를 지울지', () => {
  const before: NoticeContext = { job: 'load', chosen: '1,2', script: 'D:\\a.js', simple: '[false,null]', passwords: {} }

  it('같은 값이면 안내가 남는다', () => {
    expect(sameNoticeContext(before, { ...before })).toBe(true)
  })

  it('장비, 시나리오, 작업 종류, 주소만 넣기 값이나 방식이 바뀌면 안내가 맞지 않는다', () => {
    expect(sameNoticeContext(before, { ...before, chosen: '1' })).toBe(false)
    expect(sameNoticeContext(before, { ...before, script: 'D:\\b.js' })).toBe(false)
    expect(sameNoticeContext(before, { ...before, job: 'llm' })).toBe(false)
    expect(sameNoticeContext(before, { ...before, simple: '[true,{"url":"http://a"}]' })).toBe(false)
  })

  it('되돌려도 같은 것으로 보지 않는다: 같은 글자라도 비밀번호 칸 객체가 새로 만들어졌으면 다르다', () => {
    const passwords = { 1: 'x' }
    const saved = { ...before, passwords }
    expect(sameNoticeContext(saved, { ...before, passwords })).toBe(true)
    expect(sameNoticeContext(saved, { ...before, passwords: { 1: 'x' } })).toBe(false)
  })
})

describe('장비 이유 문장', () => {
  it('지문이 있는 장비는 아래에서 지문을 확인하라고 보인다(서버 문장은 그대로 둔다)', () => {
    expect(deviceReasonText({ reason: '맵에서 연결을 확인하고 서버 지문을 수락하세요.', fingerprint: 'SHA256:x' }))
      .toBe('처음 접속하는 서버입니다. 아래에서 지문을 확인하세요.')
  })

  it('지문이 없으면 서버의 이유를 그대로 보인다', () => {
    expect(deviceReasonText({ reason: '비밀번호가 없어 연결하지 않았습니다.', fingerprint: null }))
      .toBe('비밀번호가 없어 연결하지 않았습니다.')
  })
})
