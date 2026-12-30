import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError, CONNECTION_LOST, api, detailMessage, fileNameFrom, subscribeConnection } from './api'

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

describe('파일 이름 읽기', () => {
  it('filename*=UTF-8 퍼센트 인코딩을 한글로 읽는다', () => {
    const header = `attachment; filename="perfmanager.xlsx"; filename*=UTF-8''${encodeURIComponent('프로젝트_측정_20261226-100001.xlsx')}`
    expect(fileNameFrom(header)).toBe('프로젝트_측정_20261226-100001.xlsx')
  })
  it('헤더가 없으면 perfmanager.xlsx', () => {
    expect(fileNameFrom(null)).toBe('perfmanager.xlsx')
    expect(fileNameFrom('')).toBe('perfmanager.xlsx')
  })
  it('잘못된 퍼센트 인코딩은 무시하고 filename="..."을 쓴다', () => {
    const header = `attachment; filename="perfmanager.xlsx"; filename*=UTF-8''%E0%A4%A`
    expect(fileNameFrom(header)).toBe('perfmanager.xlsx')
  })
  it('filename*가 없으면 filename="..."을 쓴다', () => {
    expect(fileNameFrom('attachment; filename="report.xlsx"')).toBe('report.xlsx')
  })
  it('경로 구분 글자는 _로 바꾼다', () => {
    const header = `attachment; filename*=UTF-8''${encodeURIComponent('a/b\\c:d.xlsx')}`
    expect(fileNameFrom(header)).toBe('a_b_c_d.xlsx')
  })
})

describe('엑셀 저장 요청', () => {
  const xlsxHeader = `attachment; filename="perfmanager.xlsx"; filename*=UTF-8''${encodeURIComponent('프로젝트_측정_20261226-100001.xlsx')}`

  it('성공하면 파일과 한글 이름을 돌려준다', async () => {
    vi.stubGlobal('fetch', () => Promise.resolve(new Response(new Blob(['xlsx-bytes']), {
      status: 200,
      headers: { 'Content-Disposition': xlsxHeader },
    })))
    const file = await api.exportRun(1)
    expect(file.filename).toBe('프로젝트_측정_20261226-100001.xlsx')
    expect(file.blob.size).toBe('xlsx-bytes'.length)
  })
  it('404는 서버 문장을 그대로 보이고 파일을 돌려주지 않는다', async () => {
    vi.stubGlobal('fetch', () => Promise.resolve(new Response(JSON.stringify({ detail: '측정을 찾을 수 없습니다.' }), { status: 404 })))
    const error = (await api.exportRun(9).catch((caught: unknown) => caught)) as ApiError
    expect(error).toBeInstanceOf(ApiError)
    expect(error.status).toBe(404)
    expect(error.message).toBe('측정을 찾을 수 없습니다.')
  })
  it('500은 디스크 오류 문장을 그대로 보인다', async () => {
    const detail = '엑셀 파일을 만들지 못했습니다: [Errno 28] 디스크가 가득 찼습니다'
    vi.stubGlobal('fetch', () => Promise.resolve(new Response(JSON.stringify({ detail }), { status: 500 })))
    const error = (await api.exportRun(1).catch((caught: unknown) => caught)) as ApiError
    expect(error.status).toBe(500)
    expect(error.message).toBe(detail)
  })
  it('연결이 안 되면 연결 안내와 status 0, 연결 상태를 끊김으로 알린다', async () => {
    const seen: boolean[] = []
    const unsubscribe = subscribeConnection((online) => seen.push(online))
    vi.stubGlobal('fetch', () => Promise.reject(new TypeError('Failed to fetch')))
    const error = (await api.exportRun(1).catch((caught: unknown) => caught)) as ApiError
    unsubscribe()
    expect(error.status).toBe(0)
    expect(error.message).toBe(CONNECTION_LOST)
    expect(seen).toEqual([false])
  })
  it('요청을 취소하면 취소 오류를 그대로 돌리고 연결 끊김으로 알리지 않는다', async () => {
    const seen: boolean[] = []
    const unsubscribe = subscribeConnection((online) => seen.push(online))
    const controller = new AbortController()
    vi.stubGlobal('fetch', (_url: string, init: RequestInit) => new Promise((_resolve, reject) => {
      init.signal?.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')))
      controller.abort()
    }))
    const error = (await api.exportRun(1, controller.signal).catch((caught: unknown) => caught)) as Error
    unsubscribe()
    expect(error.name).toBe('AbortError')
    expect(seen).toEqual([])
  })
  it('파일을 받는 도중 취소해도 연결 끊김으로 알리지 않는다', async () => {
    const seen: boolean[] = []
    const unsubscribe = subscribeConnection((online) => seen.push(online))
    const controller = new AbortController()
    vi.stubGlobal('fetch', () => Promise.resolve({
      ok: true,
      status: 200,
      headers: new Headers({ 'Content-Disposition': xlsxHeader }),
      blob: () => {
        controller.abort()
        return Promise.reject(new DOMException('aborted', 'AbortError'))
      },
    } as unknown as Response))
    const error = (await api.exportRun(1, controller.signal).catch((caught: unknown) => caught)) as Error
    unsubscribe()
    expect(error.name).toBe('AbortError')
    expect(seen).not.toContain(false) // 응답 머리는 받았으므로 true만 올 수 있다
  })
})

describe('연결 오류 다시 보내기', () => {
  it('읽기(GET)는 연결 오류일 때 한 번 더 보낸다', async () => {
    let calls = 0
    vi.stubGlobal('fetch', () => {
      calls += 1
      return calls === 1 ? Promise.reject(new TypeError('Failed to fetch')) : Promise.resolve(new Response('null', { status: 200 }))
    })
    await expect(api.activeRun()).resolves.toBeNull()
    expect(calls).toBe(2)
  })
  it('쓰기(DELETE 등)는 연결 오류여도 다시 보내지 않는다', async () => {
    let calls = 0
    vi.stubGlobal('fetch', () => {
      calls += 1
      return Promise.reject(new TypeError('Failed to fetch'))
    })
    await expect(api.deleteDevice(1)).rejects.toBeInstanceOf(ApiError)
    expect(calls).toBe(1)
  })
})
