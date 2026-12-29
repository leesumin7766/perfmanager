// 28단계 파트 C 순수 판단 테스트: 추가 메뉴, 범례, 장비 칸 검사, 저장 뒤 단계, 선 목록.
import { describe, expect, it } from 'vitest'
import type { Device } from './api'
import { addMenuKinds, afterSaveStep, connectionProblem, legendStatuses, linkRows, modelStatus, needsKeyForCheck, showLinkCard, showSshHelp } from './deviceRules'

function device(id: number, name: string, kind: Device['kind'] = 'linux'): Device {
  return { id, name, kind, is_vm: false, host: '10.0.0.1', port: 22, username: 'u', key_path: null } as Device
}

describe('장비 추가 메뉴', () => {
  it('이 PC가 이미 있으면 메뉴에서 뺀다', () => {
    expect(addMenuKinds(false)).toEqual(['pc', 'windows', 'linux', 'mac', 'vm'])
    expect(addMenuKinds(true)).toEqual(['windows', 'linux', 'mac', 'vm'])
  })
})

describe('범례', () => {
  it('지금 있는 상태만 정해진 순서로 보인다', () => {
    expect(legendStatuses(['checking', 'connected', 'connected', 'needs_setup'])).toEqual(['connected', 'needs_setup', 'checking'])
    expect(legendStatuses([])).toEqual([])
  })
})

describe('장비 칸 검사', () => {
  it('이름, 같은 이름, 포트를 차례로 본다', () => {
    expect(connectionProblem({ name: '  ', takenNames: [], port: 22, auth: 'password', keyPath: '' })?.text).toBe('이름을 입력하세요.')
    expect(connectionProblem({ name: 'A', takenNames: ['A'], port: 22, auth: 'password', keyPath: '' })?.field).toBe('name')
    expect(connectionProblem({ name: 'A', takenNames: ['A'], port: 22, auth: 'password', keyPath: '' })?.text).toBe('같은 이름의 장비가 이미 있습니다. 다른 이름을 고르세요.')
    expect(connectionProblem({ name: 'B', takenNames: ['A'], port: 0, auth: 'password', keyPath: '' })?.text).toBe('포트는 1부터 65535까지 입력하세요.')
    expect(connectionProblem({ name: 'B', takenNames: ['A'], port: 65535, auth: 'password', keyPath: '' })).toBeNull()
    // 키 인증에서 경로를 비우면 비밀번호 인증으로 바뀌어 저장되므로 막는다
    expect(connectionProblem({ name: 'B', takenNames: [], port: 22, auth: 'key', keyPath: ' ' })?.field).toBe('key')
    expect(connectionProblem({ name: 'B', takenNames: [], port: 22, auth: 'key', keyPath: 'C:/k' })).toBeNull()
  })
})

describe('SSH 켜는 법 안내', () => {
  it('서버에 닿지 못했을 때만 보인다', () => {
    expect(showSshHelp('서버에 연결하지 못했습니다.')).toBe(true)
    expect(showSshHelp('서버 응답이 제한 시간을 넘었습니다.')).toBe(true)
    expect(showSshHelp('인증에 실패했습니다. 사용자 이름, 비밀번호 또는 키를 확인하세요.')).toBe(false)
    expect(showSshHelp('비밀번호를 입력하세요.')).toBe(false)
    expect(showSshHelp('키 파일을 읽지 못했습니다.')).toBe(false)
    expect(showSshHelp('Linux로 접속되지 않았습니다. 장비의 OS를 확인하세요.')).toBe(false)
    expect(showSshHelp('성능 카운터를 읽지 못했습니다. 계정이 관리자이거나 Performance Monitor Users 그룹에 있어야 합니다.')).toBe(false)
    expect(showSshHelp('Mac에 perl이 없어 측정할 수 없습니다.')).toBe(false)
    expect(showSshHelp('서버에 vmstat이 없습니다.')).toBe(false)
  })
})

describe('저장한 뒤 단계', () => {
  it('주소나 사용자 이름이 없으면 설정이 더 필요하다', () => {
    expect(afterSaveStep({ host: null, username: 'u', keyPath: null, password: 'x' })).toBe('needs_setup')
    expect(afterSaveStep({ host: 'h', username: null, keyPath: '/k', password: '' })).toBe('needs_setup')
  })

  it('키나 비밀번호가 있으면 바로 확인하고, 비밀번호를 비웠으면 저장만 한다', () => {
    expect(afterSaveStep({ host: 'h', username: 'u', keyPath: '/k', password: '' })).toBe('check')
    expect(afterSaveStep({ host: 'h', username: 'u', keyPath: null, password: 'pw' })).toBe('check')
    expect(afterSaveStep({ host: 'h', username: 'u', keyPath: null, password: '' })).toBe('saved')
  })
})

describe('선 목록', () => {
  const devices = [device(1, 'A'), device(2, 'B'), device(3, 'C')]
  it('양쪽 장비가 있는 선만 이름으로 보인다', () => {
    const links = [
      { id: 10, a_id: 1, b_id: 2 },
      { id: 11, a_id: 2, b_id: 9 }, // 9번 장비는 없다
    ]
    expect(linkRows(links, devices)).toEqual([{ id: 10, a: 'A', b: 'B' }])
  })

  it('선이 없고 이을 장비가 둘 미만이면 카드를 감춘다', () => {
    expect(showLinkCard([], [device(1, 'A')])).toBe(false)
    expect(showLinkCard([], devices)).toBe(true)
    expect(showLinkCard([{ id: 10, a_id: 1, b_id: 2 }], [device(1, 'A')])).toBe(false)
  })
})

describe('모델 줄의 상태와 키 묻기', () => {
  it('확인 결과가 없으면 확인 전이고, 있으면 연결됨이나 실패다', () => {
    expect(modelStatus(null)).toBe('unchecked')
    expect(modelStatus(undefined)).toBe('unchecked')
    expect(modelStatus({ ok: true })).toBe('connected')
    expect(modelStatus({ ok: false })).toBe('failed')
  })

  it('키가 필요한 모델만 연결 확인 전에 키를 묻는다', () => {
    expect(needsKeyForCheck({ needs_key: true })).toBe(true)
    expect(needsKeyForCheck({ needs_key: false })).toBe(false)
  })
})
