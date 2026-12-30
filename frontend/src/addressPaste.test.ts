// 주소 한 번에 붙여 넣기(사이클 19): 접속 명령을 사용자, 주소, 포트, 키 경로로 나눈다.
import { describe, expect, it } from 'vitest'
import { splitAddress } from './addressPaste'

describe('붙여 넣은 접속 명령 나누기', () => {
  it('사용자@주소:포트', () => {
    expect(splitAddress('root@192.0.2.10:2222')).toEqual({ ok: true, value: { user: 'root', host: '192.0.2.10', port: 2222 } })
  })
  it('ssh -p 포트 사용자@주소', () => {
    expect(splitAddress('ssh -p 2222 root@192.0.2.10')).toEqual({ ok: true, value: { user: 'root', host: '192.0.2.10', port: 2222 } })
  })
  it('ssh -i 키 경로(큰따옴표 안의 공백과 역슬래시 그대로) 사용자@주소', () => {
    expect(splitAddress('ssh -i "C:\\키 폴더\\id" ubuntu@host')).toEqual({
      ok: true,
      value: { user: 'ubuntu', host: 'host', keyPath: 'C:\\키 폴더\\id' },
    })
  })
  it('IPv6는 대괄호 안을 주소로, 뒤의 포트를 포트로 쓴다', () => {
    expect(splitAddress('[::1]:22')).toEqual({ ok: true, value: { host: '::1', port: 22 } })
    expect(splitAddress('root@[fe80::1]:2200')).toEqual({ ok: true, value: { user: 'root', host: 'fe80::1', port: 2200 } })
  })
  it('포트 없는 IPv6 주소는 그대로 주소다', () => {
    expect(splitAddress('fe80::1')).toEqual({ ok: true, value: { host: 'fe80::1' } })
  })
  it('비밀번호가 든 모양은 나누지 않고 막는다', () => {
    expect(splitAddress('user:secret@host')).toEqual({ ok: false, message: '주소에 비밀번호를 넣지 마세요.' })
  })
  it('나눌 수 없으면 null이다(글자를 그대로 둔다)', () => {
    expect(splitAddress('')).toBeNull()
    expect(splitAddress('just words here')).toBeNull()
    expect(splitAddress('root@host:99999')).toBeNull()
    expect(splitAddress('ssh -x 1 root@host')).toBeNull()
    expect(splitAddress('ssh -i "unclosed root@host')).toBeNull()
    expect(splitAddress('192.0.2.10')).toEqual({ ok: true, value: { host: '192.0.2.10' } })
  })
})
