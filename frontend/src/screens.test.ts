import { describe, expect, it } from 'vitest'
import { changedConnectionIds } from './refresh'

// 화면 소스 전부(도움말과 테스트 제외)를 읽어 금지한 것이 없는지 본다.
const SOURCES = import.meta.glob(['./**/*.{ts,tsx,css}', '!./help/**', '!./**/*.test.ts'], {
  query: '?raw',
  import: 'default',
  eager: true,
}) as Record<string, string>

describe('금지한 대화 상자와 떠나기 확인', () => {
  it('alert, confirm, prompt를 부르지 않는다', () => {
    const found = Object.entries(SOURCES).filter(([, text]) => /(^|[^A-Za-z_$.])(alert|confirm|prompt)\s*\(/.test(text))
    expect(found.map(([path]) => path)).toEqual([])
    const windowCalls = Object.values(SOURCES).filter((text) => /window\.(alert|confirm|prompt)\s*\(/.test(text))
    expect(windowCalls).toEqual([])
  })
  it('떠나기 확인(beforeunload)을 쓰지 않는다', () => {
    expect(Object.values(SOURCES).some((text) => text.includes('beforeunload'))).toBe(false)
  })
})

describe('다시 읽기: 접속 정보가 바뀐 장비만', () => {
  const before = [
    { id: 1, host: '10.0.0.1', port: 22, username: 'a', key_path: null },
    { id: 2, host: '10.0.0.2', port: 22, username: 'b', key_path: null },
    { id: 3, host: null, port: null, username: null, key_path: null, name: '이름만 바뀜' },
  ]
  it('주소가 바뀐 장비만 고른다', () => {
    const after = [
      { ...before[0], host: '10.0.0.9' },
      before[1],
      { ...before[2], name: '새 이름' },
    ]
    expect(changedConnectionIds(before, after)).toEqual([1])
  })
  it('바뀐 것이 없으면 아무것도 고르지 않는다', () => {
    expect(changedConnectionIds(before, before)).toEqual([])
  })
  it('새로 생긴 장비와 사라진 장비는 고르지 않는다', () => {
    const after = [before[0], { id: 9, host: '10.0.0.9', port: 22, username: 'z', key_path: null }]
    expect(changedConnectionIds(before, after)).toEqual([])
  })
})

describe('이름 붙은 단추와 그래프', () => {
  const read = (suffix: string) => Object.entries(SOURCES).find(([path]) => path.endsWith(suffix))?.[1] ?? ''
  it('장비 탭의 단추는 장비 이름을 붙인다', () => {
    // 28단계 파트 C: 장비 목록은 MapList가 맡는다(DeviceSection은 없어졌다).
    const text = read('components/MapList.tsx')
    for (const label of ['측정에 넣기', '작업', '연결 확인', '삭제']) {
      expect(text).toContain(`\`\${device.name} ${label}\``)
    }
  })
  it('LLM 모델 탭의 단추는 모델 이름을 붙인다', () => {
    const text = read('components/LlmModelSection.tsx')
    expect(text).toContain('`${model.name} 연결 확인`')
    expect(text).toContain('`${model.name} 삭제 확인`')
  })
  it('프로젝트 목록의 삭제 줄은 프로젝트 이름을 붙인다', () => {
    const text = read('pages/ProjectsPage.tsx')
    expect(text).toContain('`${project.name} 삭제`')
    expect(text).toContain('`${project.name} 삭제 확인`')
  })
  it('그래프는 무엇인지 알리는 이름이 있다', () => {
    const text = read('components/Chart.tsx')
    expect(text).toContain('role="img"')
    expect(text).toContain('aria-label=')
  })
})
