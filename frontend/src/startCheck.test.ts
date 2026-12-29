// 24단계: 시작하기 전에 확인의 화면 판단 테스트. 409 응답 읽기, 지문, 장비 수 안내, 시나리오 확인 키.
import { describe, expect, it } from 'vitest'
import { ApiError } from './api'
import { notStartedNote, notStartedOf, scriptCheckKey } from './startCheck'

const DETAIL = {
  code: 'devices_not_ready',
  message: '연결하지 못한 장비가 2대 있어 작업을 시작하지 않았습니다.',
  devices: [
    { id: 7, name: '서버 B', reason: '접속 실패: ***', fingerprint: 'SHA256:처음지문' },
    { id: 8, name: '서버 C', reason: '비밀번호가 없어 연결하지 않았습니다.', fingerprint: null },
  ],
}

describe('409 devices_not_ready 읽기', () => {
  it('장비마다 이유와 지문을 읽는다. 지문이 없으면 null이다', () => {
    const found = notStartedOf(new ApiError(409, '문장', DETAIL))
    expect(found).toEqual({
      message: '연결하지 못한 장비가 2대 있어 작업을 시작하지 않았습니다.',
      devices: [
        { id: 7, name: '서버 B', reason: '접속 실패: ***', fingerprint: 'SHA256:처음지문' },
        { id: 8, name: '서버 C', reason: '비밀번호가 없어 연결하지 않았습니다.', fingerprint: null },
      ],
    })
  })

  it('다른 409나 다른 상태는 이 안내가 아니다', () => {
    expect(notStartedOf(new ApiError(409, '이미 진행 중인 측정이 있습니다.', '이미 진행 중인 측정이 있습니다.'))).toBeNull()
    expect(notStartedOf(new ApiError(422, '문장', DETAIL))).toBeNull()
    expect(notStartedOf(new Error('네트워크'))).toBeNull()
    expect(notStartedOf(new ApiError(409, '문장', { code: 'changed_host_key' }))).toBeNull()
    expect(notStartedOf(new ApiError(409, '문장', null))).toBeNull()
  })

  it('모양이 맞지 않는 장비 항목은 건너뛴다', () => {
    const found = notStartedOf(new ApiError(409, '문장', {
      code: 'devices_not_ready',
      message: '문장',
      devices: [{ id: 'x', name: '잘못' }, null, { id: 3, name: '서버 D' }],
    }))
    expect(found?.devices).toEqual([{ id: 3, name: '서버 D', reason: '', fingerprint: null }])
  })

  it('지문 칸이 문자열이 아니면 지문이 없다고 본다', () => {
    const found = notStartedOf(new ApiError(409, '문장', {
      code: 'devices_not_ready',
      message: '문장',
      devices: [{ id: 1, name: 'A', reason: 'r', fingerprint: 5 }],
    }))
    expect(found?.devices[0].fingerprint).toBeNull()
  })
})

describe('안내 문장과 시나리오 확인 키', () => {
  it('측정 목록과 측정 화면에 보이는 장비 수는 0이면 없다', () => {
    expect(notStartedNote(undefined)).toBeNull()
    expect(notStartedNote(0)).toBeNull()
    expect(notStartedNote(2)).toBe('장비 2대 측정 안 됨')
  })

  it('시나리오 확인 키는 도구와 경로로 정해진다. 바뀌면 다른 키다', () => {
    expect(scriptCheckKey('k6', 'D:\\a.js')).toBe('k6|D:\\a.js')
    expect(scriptCheckKey('k6', 'D:\\a.js')).not.toBe(scriptCheckKey('jmeter', 'D:\\a.js'))
    expect(scriptCheckKey('k6', 'D:\\a.js')).not.toBe(scriptCheckKey('k6', 'D:\\b.js'))
  })
})
