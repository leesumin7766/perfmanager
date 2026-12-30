// 진단 카드의 판단. 계산은 서버(diagnosis.py)가 하고, 여기서는 글자와 순서만 정한다(vitest로 확인한다).
import type { Diagnosis, Finding } from './api'

// 그래프의 기준선(%). 서버 diagnosis.py의 HIGH_LIMIT과 cpu_high, mem_high의 기준과 같다. 바꾸면 서버도 바꾼다.
export const CPU_LIMIT = 90
export const MEM_LIMIT = 90

// CPU와 메모리 그래프에만 기준선을 긋는다. 그 밖의 지표에는 없다.
export function limitOf(metric: string): number | undefined {
  if (metric === 'cpu_percent') {
    return CPU_LIMIT
  }
  if (metric === 'mem_percent') {
    return MEM_LIMIT
  }
  return undefined
}

// 머리 줄의 결론. 문제와 주의를 센다. 둘 다 없을 때만 ok와 unknown을 가른다.
export function conclusionOf(diagnosis: Diagnosis): string {
  const problems = diagnosis.findings.filter((finding) => finding.level === 'bad').length
  const warnings = diagnosis.findings.filter((finding) => finding.level === 'warn').length
  const parts: string[] = []
  if (problems > 0) {
    parts.push(`문제 ${problems}건`)
  }
  if (warnings > 0) {
    parts.push(`주의 ${warnings}건`)
  }
  if (parts.length > 0) {
    return parts.join(' · ')
  }
  return diagnosis.level === 'ok' ? '문제가 보이지 않습니다' : '판단할 값이 부족합니다'
}

// 항목 왼쪽의 글자표. 판단 못 함은 색을 쓰지 않는다.
export function badgeLabel(finding: Finding): string {
  if (finding.level === 'bad') {
    return '문제'
  }
  if (finding.level === 'warn') {
    return '주의'
  }
  return '판단 못 함'
}

export function badgeTone(finding: Finding): 'bad' | 'warn' | undefined {
  if (finding.level === 'bad') {
    return 'bad'
  }
  if (finding.level === 'warn') {
    return 'warn'
  }
  return undefined
}

// 머리 줄의 점 색. 판단할 값이 부족하면 회색이다.
export function conclusionTone(diagnosis: Diagnosis): 'bad' | 'warn' | 'ok' | 'idle' {
  if (diagnosis.level === 'bad') {
    return 'bad'
  }
  if (diagnosis.level === 'warn') {
    return 'warn'
  }
  return diagnosis.level === 'ok' ? 'ok' : 'idle'
}

// 항목은 처음에 첫 번째만 조치를 펼친다.
export function openByDefault(index: number): boolean {
  return index === 0
}

// `로 감싼 글자는 코드로 보인다. 짝이 없는 `는 그냥 글자로 둔다.
export function splitCode(text: string): { text: string; code: boolean }[] {
  const pieces = text.split('`')
  if (pieces.length % 2 === 0) {
    return [{ text, code: false }]
  }
  return pieces.flatMap((piece, index) => (piece === '' ? [] : [{ text: piece, code: index % 2 === 1 }]))
}
