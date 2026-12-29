// 장비 종류의 판단. 접속하는 장비인지, 측정 중 값이 바로 나오는지, 메모리 기준이 같은지를 확인한다.
import { describe, expect, it } from 'vitest'
import { isConnected, isDevice, isStreaming, memoryBasis, mixedMemoryBasis, targetKindName } from './kinds'
import { kindText, mapKindOf } from './map'
import { sshHelpOf } from './deviceRules'

describe('접속하는 장비와 장비', () => {
  it('linux, windows_remote, mac은 접속하는 장비다', () => {
    expect(['linux', 'windows_remote', 'mac'].every(isConnected)).toBe(true)
    expect(isConnected('windows')).toBe(false) // 이 PC는 접속하지 않는다
    expect(isConnected('self')).toBe(false)
  })
  it('이 PC까지 장비다', () => {
    expect(isDevice('windows')).toBe(true)
    expect(isDevice('mac')).toBe(true)
    expect(isDevice('load')).toBe(false)
  })
})

describe('측정 중 값이 바로 나오는 장비', () => {
  it('이 PC, 원격 Windows, Mac은 바로 나오고 Linux는 끝난 뒤에 나온다', () => {
    expect(isStreaming('windows')).toBe(true)
    expect(isStreaming('windows_remote')).toBe(true)
    expect(isStreaming('mac')).toBe(true)
    expect(isStreaming('linux')).toBe(false)
  })
})

describe('메모리 기준', () => {
  it('이 PC와 원격 Windows는 같은 기준이다', () => {
    expect(memoryBasis('windows')).toBe(memoryBasis('windows_remote'))
  })
  it('계산 기준이 다른 장비가 둘 이상 있을 때만 섞였다고 본다', () => {
    const sides = (kinds: string[]) => kinds.map((kind) => ({ kind, hasMemory: true }))
    expect(mixedMemoryBasis(sides(['windows', 'windows_remote']))).toBe(false)
    expect(mixedMemoryBasis(sides(['windows', 'linux']))).toBe(true)
    expect(mixedMemoryBasis(sides(['linux', 'mac']))).toBe(true)
    expect(mixedMemoryBasis([{ kind: 'windows', hasMemory: true }, { kind: 'mac', hasMemory: false }])).toBe(false)
  })
})

describe('화면 이름과 아이콘', () => {
  it('원격 Windows도 Windows로 부른다', () => {
    expect(targetKindName('windows_remote')).toBe('Windows')
    expect(targetKindName('mac')).toBe('Mac')
  })
  it('VM은 고른 OS를 함께 적는다', () => {
    expect(kindText({ kind: 'windows_remote', is_vm: true })).toBe('VM (Windows)')
    expect(kindText({ kind: 'linux', is_vm: true })).toBe('VM (Linux)')
    expect(kindText({ kind: 'mac', is_vm: false })).toBe('Mac')
    expect(kindText({ kind: 'windows', is_vm: false })).toBe('Windows')
  })
  it('VM의 아이콘은 OS와 관계없이 VM이다', () => {
    expect(mapKindOf({ kind: 'linux', is_vm: true })).toBe('vm')
    expect(mapKindOf({ kind: 'windows_remote', is_vm: true })).toBe('vm')
    expect(mapKindOf({ kind: 'mac', is_vm: false })).toBe('mac')
    expect(mapKindOf({ kind: 'windows_remote', is_vm: false })).toBe('windows')
  })
})

describe('SSH 안내는 OS마다 다르다', () => {
  it('Windows는 PowerShell 명령을 주고, Mac은 명령 없이 한 줄이다', () => {
    expect(sshHelpOf('windows_remote').command).toContain('Add-WindowsCapability')
    expect(sshHelpOf('mac').command).toBeUndefined()
    expect(sshHelpOf('mac').lead).toContain('원격 로그인')
    expect(sshHelpOf('linux').command).toBe('sudo apt install openssh-server')
  })
})
