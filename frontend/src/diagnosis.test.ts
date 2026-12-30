// 진단 카드의 판단: 결론 글자, 판단 못 함의 글자, 처음 펼친 항목, `` ` `` 나누기.
import { describe, expect, it } from 'vitest'
import type { Diagnosis, Finding } from './api'
import { badgeLabel, badgeTone, conclusionOf, conclusionTone, CPU_LIMIT, limitOf, MEM_LIMIT, openByDefault, splitCode } from './diagnosis'

describe('그래프 기준선', () => {
  it('CPU와 메모리에만 90%를 긋는다', () => {
    expect(limitOf('cpu_percent')).toBe(CPU_LIMIT)
    expect(limitOf('mem_percent')).toBe(MEM_LIMIT)
    expect(CPU_LIMIT).toBe(90)
    expect(limitOf('disk_read_bytes_per_sec')).toBeUndefined()
    expect(limitOf('load_response_avg_ms')).toBeUndefined()
  })
})

function finding(level: Finding['level'], title = '제목'): Finding {
  return { code: 'cpu_high', level, target: '서버', metric: 'cpu_percent', title, evidence: '근거', actions: ['조치'], start: null, end: null }
}

function diagnosis(level: Diagnosis['level'], findings: Finding[]): Diagnosis {
  return { run_id: 1, level, findings }
}

describe('결론 글자', () => {
  it('문제만, 주의만, 섞인 경우', () => {
    expect(conclusionOf(diagnosis('bad', [finding('bad')]))).toBe('문제 1건')
    expect(conclusionOf(diagnosis('warn', [finding('warn')]))).toBe('주의 1건')
    expect(conclusionOf(diagnosis('bad', [finding('bad'), finding('warn'), finding('warn')]))).toBe('문제 1건 · 주의 2건')
  })
  it('문제가 없으면 ok와 unknown을 가른다', () => {
    expect(conclusionOf(diagnosis('ok', []))).toBe('문제가 보이지 않습니다')
    expect(conclusionOf(diagnosis('unknown', [finding('unknown')]))).toBe('판단할 값이 부족합니다')
    expect(conclusionOf(diagnosis('unknown', []))).toBe('판단할 값이 부족합니다')
  })
  it('판단 못 함이 있어도 문제나 주의가 있으면 그 건수를 쓴다', () => {
    expect(conclusionOf(diagnosis('bad', [finding('bad'), finding('unknown')]))).toBe('문제 1건')
  })
  it('점의 색: 판단할 값이 부족하면 회색', () => {
    expect(conclusionTone(diagnosis('bad', []))).toBe('bad')
    expect(conclusionTone(diagnosis('warn', []))).toBe('warn')
    expect(conclusionTone(diagnosis('ok', []))).toBe('ok')
    expect(conclusionTone(diagnosis('unknown', []))).toBe('idle')
  })
})

describe('항목의 글자표', () => {
  it('문제, 주의, 판단 못 함', () => {
    expect(badgeLabel(finding('bad'))).toBe('문제')
    expect(badgeLabel(finding('warn'))).toBe('주의')
    expect(badgeLabel(finding('unknown'))).toBe('판단 못 함')
  })
  it('판단 못 함은 색을 쓰지 않는다', () => {
    expect(badgeTone(finding('unknown'))).toBeUndefined()
    expect(badgeTone(finding('bad'))).toBe('bad')
  })
})

describe('처음 펼친 항목', () => {
  it('첫 항목만 조치를 펼친다', () => {
    expect(openByDefault(0)).toBe(true)
    expect(openByDefault(1)).toBe(false)
    expect(openByDefault(2)).toBe(false)
  })
})

describe('` 나누기', () => {
  it('짝이 맞는 `로 감싼 글자는 코드다', () => {
    expect(splitCode('`top`을 실행하고 Shift+P를 누르세요.')).toEqual([
      { text: 'top', code: true },
      { text: '을 실행하고 Shift+P를 누르세요.', code: false },
    ])
  })
  it('글자가 없으면 그대로 둔다', () => {
    expect(splitCode('조치 없음')).toEqual([{ text: '조치 없음', code: false }])
  })
  it('짝이 없는 `는 글자로 둔다', () => {
    expect(splitCode('a `b')).toEqual([{ text: 'a `b', code: false }])
  })
})
