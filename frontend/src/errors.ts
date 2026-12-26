import { ApiError } from './api'

// 화면에 보일 오류 문장. 알 수 없는 오류는 일반 안내로 바꾼다.
export function messageOf(error: unknown): string {
  if (error instanceof ApiError) {
    return error.message
  }
  return '알 수 없는 오류가 났습니다.'
}

// 서버에 닿지 못한 오류. 위쪽 안내가 알리므로 본문에는 따로 적지 않는다.
export function isConnectionError(error: unknown): boolean {
  return error instanceof ApiError && error.status === 0
}
