// 연결 오류를 칸에 잇기(사이클 24) 판단 테스트.
import { describe, expect, it } from 'vitest'
import { fieldOfConnectionError } from './connectionField'

describe('연결 오류가 붙는 칸', () => {
  it('주소에 닿지 않음 또는 제한 시간 → 주소', () => {
    expect(fieldOfConnectionError('서버에 연결하지 못했습니다.', false)).toBe('host')
    expect(fieldOfConnectionError('서버 응답이 제한 시간을 넘었습니다.', true)).toBe('host')
  })
  it('포트에서 듣는 곳이 없음(거절) → 포트, 주소 불통과 시간 초과는 주소', () => {
    expect(fieldOfConnectionError('서버가 연결을 거절했습니다. 포트를 확인하세요.', false)).toBe('port')
    expect(fieldOfConnectionError('서버에 연결하지 못했습니다.', false)).toBe('host')
  })
  it('인증 실패는 비밀번호 또는 키 칸에 잇는다(장비의 인증 방식으로)', () => {
    const message = '인증에 실패했습니다. 사용자 이름, 비밀번호 또는 키를 확인하세요.'
    expect(fieldOfConnectionError(message, false)).toBe('password')
    expect(fieldOfConnectionError(message, true)).toBe('key')
    expect(fieldOfConnectionError('비밀번호 또는 SSH 키 파일이 필요합니다.', false)).toBe('password')
  })
  it('키 파일을 읽지 못함 → 키 경로', () => {
    expect(fieldOfConnectionError('키 파일을 읽지 못했습니다.', true)).toBe('key')
  })
  it('나머지는 칸에 잇지 않는다(위쪽에 둔다)', () => {
    expect(fieldOfConnectionError('SSH 연결을 완료하지 못했습니다.', false)).toBeNull()
    expect(fieldOfConnectionError('처음 접속하는 서버입니다. 지문을 확인하세요.', false)).toBeNull()
  })
})
