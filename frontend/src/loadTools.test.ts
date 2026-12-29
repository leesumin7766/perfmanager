import { describe, expect, it } from 'vitest'
import type { LoadTools } from './api'
import { changeTool, changeToolPath, downloadView, EMPTY_LOAD_FORM, fillToolPaths, missingItems, toolProblem } from './load'

const MB = 1024 * 1024
const item = (name: string, size: number) => ({
  name,
  version: '1',
  size: size * MB,
  source: 'example.org',
  license: 'X',
  path: null,
  home: `C:\\data\\tools\\${name}-1`,
})
const NONE: LoadTools = {
  items: { java: item('Java(Eclipse Temurin)', 40), jmeter: item('JMeter', 60), k6: item('k6', 30) },
  download: { state: 'idle', items: [], item: null, step: null, received: 0, error: null },
}
const JMETER = changeTool(EMPTY_LOAD_FORM, 'jmeter')
const having = (paths: Partial<Record<'java' | 'jmeter' | 'k6', string>>): LoadTools => ({
  ...NONE,
  items: {
    java: { ...NONE.items.java, path: paths.java ?? null },
    jmeter: { ...NONE.items.jmeter, path: paths.jmeter ?? null },
    k6: { ...NONE.items.k6, path: paths.k6 ?? null },
  },
})

describe('부하 도구가 없을 때', () => {
  it('JMeter는 Java까지, k6는 k6만 필요하다', () => {
    expect(missingItems(JMETER, NONE)).toEqual(['jmeter', 'java'])
    expect(missingItems(EMPTY_LOAD_FORM, NONE)).toEqual(['k6'])
  })
  it('아직 읽지 못했으면 없다고 하지 않는다', () => {
    expect(missingItems(JMETER, null)).toEqual([])
    expect(toolProblem(JMETER, null)).toBeNull()
  })
  it('경로를 직접 적었으면 Java만 확인한다', () => {
    const typed = changeToolPath(JMETER, 'D:\\jmeter')
    expect(missingItems(typed, NONE)).toEqual(['java'])
    expect(missingItems(typed, having({ java: 'C:\\java.exe' }))).toEqual([])
  })
  it('내려받은 폴더를 지웠으면 기억한 경로가 있어도 다시 받게 한다', () => {
    const remembered = changeToolPath(JMETER, 'c:\\data\\tools\\jmeter-1')
    expect(missingItems(remembered, NONE)).toEqual(['jmeter', 'java'])
  })
  it('시작을 누르면 이유를 알린다', () => {
    expect(toolProblem(JMETER, NONE)).toBe('이 PC에 JMeter와 Java가 없습니다. 부하 도구 설정의 "내려받기"를 누르세요.')
    const running: LoadTools = { ...NONE, download: { ...NONE.download, state: 'running' } }
    expect(toolProblem(JMETER, running)).toContain('내려받는 중')
    expect(toolProblem(JMETER, having({ java: 'a', jmeter: 'b' }))).toBeNull()
  })
  it('찾은 경로는 빈 칸에만 채운다', () => {
    const found = having({ jmeter: 'C:\\found', k6: 'C:\\k6.exe' })
    const typed = changeToolPath(JMETER, 'D:\\mine')
    const filled = fillToolPaths(typed, found)
    expect(filled.paths.jmeter.toolPath).toBe('D:\\mine')
    expect(filled.paths.k6.toolPath).toBe('C:\\k6.exe')
    expect(fillToolPaths(filled, found)).toBe(filled)
  })
  it('진행률은 받을 것 전체를 기준으로 한다', () => {
    const view = downloadView({
      ...NONE,
      download: { state: 'running', items: ['java', 'jmeter'], item: 'jmeter', step: 'download', received: 30 * MB, error: null },
    })
    expect(view).toEqual({ title: 'JMeter 내려받는 중', percent: 70, detail: '70MB / 100MB' })
  })
})
