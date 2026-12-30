import { describe, expect, it } from 'vitest'
import { splitFailure } from './failureText'

describe('실패 문장 나누기', () => {
  it('이유와 원문을 나눈다', () => {
    expect(splitFailure('주소를 찾을 수 없습니다.\n\nERRO lookup x: no such host')).toEqual({
      reason: '주소를 찾을 수 없습니다.',
      raw: 'ERRO lookup x: no such host',
    })
  })
  it('빈 줄이 없으면 전부 이유다', () => {
    expect(splitFailure('perfmanager가 비정상 종료되어 측정이 중단되었습니다.')).toEqual({
      reason: 'perfmanager가 비정상 종료되어 측정이 중단되었습니다.',
      raw: null,
    })
  })
  it('원문이 비어 있으면 원문은 없다', () => {
    expect(splitFailure('이유만\n\n')).toEqual({ reason: '이유만', raw: null })
  })
})
