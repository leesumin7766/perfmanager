// 측정 대상의 표시 규칙. 시작하지 못한 장비는 "실패"가 아니라 "연결 안 됨"이나 "시작하지 못함"으로 쓰고,
// 그래프, 요약 숫자, 통계 표에 넣지 않는다.

import type { RunTarget } from './api'
import { statusLabel } from './format'

export function isNotStarted(target: Pick<RunTarget, 'start_result'>): boolean {
  return target.start_result !== null
}

// 시작하지 못한 이유의 한국어 이름. 시작한 대상이면 null이다.
export function notStartedLabel(target: Pick<RunTarget, 'start_result'>): string | null {
  switch (target.start_result) {
    case 'not_connected':
      return '연결 안 됨'
    case 'start_failed':
      return '시작하지 못함'
    default:
      return null
  }
}

// 상태 칸에 쓰는 말. 시작하지 못한 대상은 이유를, 시작한 대상은 측정 상태를 쓴다.
export function targetStateLabel(target: RunTarget): string {
  return notStartedLabel(target) ?? statusLabel(target.status)
}

// 그래프, 요약, 통계 표, 비교에 넣을 대상. 시작하지 못한 대상은 뺀다.
export function measuredTargets(targets: RunTarget[]): RunTarget[] {
  return targets.filter((target) => !isNotStarted(target))
}

// 측정하지 못한 항목 칸. 시작하지 못한 대상은 '-', 시작한 대상은 목록이 없으면 '없음'이다.
export function missingCell(target: RunTarget, labels: string[]): string {
  if (isNotStarted(target)) {
    return '-'
  }
  return labels.length > 0 ? labels.join(', ') : '없음'
}
