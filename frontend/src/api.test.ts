import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError, CONNECTION_LOST, api, detailMessage } from './api'

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('세 가지 detail 형식', () => {
  it('문자열은 그대로', () => {
    expect(detailMessage('프로젝트를 찾을 수 없습니다.')).toBe('프로젝트를 찾을 수 없습니다.')
  })
  it('목록은 각 msg를 줄바꿈으로 잇는다', () => {
    const detail = [
      { loc: ['body', 'name'], msg: '필수 항목입니다.', type: 'missing' },
      { loc: ['body', 'port'], msg: '입력값이 올바르지 않습니다.', type: 'int_parsing' },
    ]
    expect(detailMessage(detail)).toBe('이름: 필수 항목입니다.\n포트: 입력값이 올바르지 않습니다.')
  })
  it('목록에 msg가 없으면 안내', () => {
    expect(detailMessage([{ loc: ['body'] }])).toBe('입력값을 확인하세요.')
  })
  it('객체는 message를 쓴다. [object Object]는 나오지 않는다', () => {
    const detail = { code: 'unknown_host_key', message: '처음 접속하는 서버입니다. 지문을 확인하세요.' }
    expect(detailMessage(detail)).toBe('처음 접속하는 서버입니다. 지문을 확인하세요.')
    expect(detailMessage(detail)).not.toContain('[object Object]')
  })
  it('알 수 없는 형식은 일반 안내', () => {
    expect(detailMessage(null)).toBe('요청을 처리하지 못했습니다.')
    expect(detailMessage(42)).toBe('요청을 처리하지 못했습니다.')
  })
})

describe('요청 실패 처리', () => {
  it('연결이 안 되면 한국어 안내와 status 0', async () => {
    vi.stubGlobal('fetch', () => Promise.reject(new TypeError('Failed to fetch')))
    const error = await api.health().catch((caught: unknown) => caught)
    expect(error).toBeInstanceOf(ApiError)
    expect((error as ApiError).status).toBe(0)
    expect((error as ApiError).message).toBe(CONNECTION_LOST)
  })
  it('409 객체 detail은 message와 원래 detail을 함께 준다', async () => {
    const detail = { code: 'changed_host_key', message: '저장된 서버 키와 다릅니다.' }
    vi.stubGlobal('fetch', () => Promise.resolve(new Response(JSON.stringify({ detail }), { status: 409 })))
    const error = (await api.checkDevice(1, {}).catch((caught: unknown) => caught)) as ApiError
    expect(error.status).toBe(409)
    expect(error.message).toBe('저장된 서버 키와 다릅니다.')
    expect(error.detail).toEqual(detail)
  })
  it('성공하면 응답 본문을 돌려준다', async () => {
    vi.stubGlobal('fetch', () => Promise.resolve(new Response('{"status":"ok"}', { status: 200 })))
    await expect(api.health()).resolves.toEqual({ status: 'ok' })
  })
})
