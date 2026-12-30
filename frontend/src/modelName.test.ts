// 모델 등록 칸의 이름은 모델 이름을 따른다. 같은 이름이 있으면 번호를 붙인다(사이클 36 정정).
import { describe, expect, it } from 'vitest'
import { modelNameFor } from './llm'

describe('modelNameFor', () => {
  it('모델 이름을 그대로 쓴다', () => {
    expect(modelNameFor('llama3.1', [])).toBe('llama3.1')
    expect(modelNameFor('  gpt-4o  ', ['other'])).toBe('gpt-4o')
  })
  it('같은 이름이 있으면 뒤에 번호를 붙인다(대소문자 무시)', () => {
    expect(modelNameFor('llama3', ['llama3'])).toBe('llama3 2')
    expect(modelNameFor('LLAMA3', ['llama3', 'llama3 2'])).toBe('LLAMA3 3')
  })
  it('모델 이름이 비면 빈 이름이다', () => {
    expect(modelNameFor('   ', ['x'])).toBe('')
  })
})
