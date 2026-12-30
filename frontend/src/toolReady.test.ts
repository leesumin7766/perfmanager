// 도구 준비 판정 하나(사이클 31 보충): 선택지와 칸이 같이 쓴다.
import { describe, expect, it } from 'vitest'
import { toolReady } from './load'

describe('toolReady', () => {
  it('적은 경로가 서버에서 확인됐으면 준비됨(이 PC에서 찾지 못했어도)', () => {
    expect(toolReady('D:\\tools\\k6.exe', null, 'D:\\tools\\k6.exe')).toBe(true)
  })
  it('이 PC에서 찾은 경로와 같아도 준비됨', () => {
    expect(toolReady('C:\\k6\\k6.exe', 'C:\\k6\\k6.exe', null)).toBe(true)
  })
  it('따옴표와 공백은 뗀 뒤에 비교한다', () => {
    expect(toolReady('  "D:\\tools\\k6.exe" ', null, 'D:\\tools\\k6.exe')).toBe(true)
  })
  it('경로가 비었거나 확인되지 않았으면 받기 필요', () => {
    expect(toolReady('', 'C:\\k6\\k6.exe', 'C:\\k6\\k6.exe')).toBe(false)
    expect(toolReady('D:\\other\\k6.exe', 'C:\\k6\\k6.exe', null)).toBe(false)
    expect(toolReady('D:\\other\\k6.exe', null, 'D:\\tools\\k6.exe')).toBe(false)
  })
})
