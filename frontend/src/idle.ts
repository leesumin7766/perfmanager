// 작업 전후 유휴 시간(31단계)의 순수 판단: 칸 읽기, 검사, 진행 단계 글자.
// 빈 칸은 0이다. 정수 0부터 600까지만 받는다.

export const IDLE_MAX_SEC = 600
export const IDLE_BEFORE_LABEL = '시작 전 유휴(초)'
export const IDLE_AFTER_LABEL = '종료 전 유휴(초)'

export type IdleParse = { ok: true; value: number } | { ok: false; error: string }

export function parseIdle(text: string, label: string): IdleParse {
  const trimmed = text.trim()
  if (trimmed === '') {
    return { ok: true, value: 0 }
  }
  const value = Number(trimmed)
  if (!/^\d+$/.test(trimmed) || value > IDLE_MAX_SEC) {
    return { ok: false, error: `${label}은(는) 0초부터 600초까지 정수로 입력하세요.` }
  }
  return { ok: true, value }
}

// 두 칸의 합(검사를 통과한 값만). 차례로 잰 예상 시간에 측정마다 더한다.
export function idleSum(beforeText: string, afterText: string): number {
  const before = parseIdle(beforeText, IDLE_BEFORE_LABEL)
  const after = parseIdle(afterText, IDLE_AFTER_LABEL)
  return (before.ok ? before.value : 0) + (after.ok ? after.value : 0)
}

// 진행 중인 측정이 지금 기다리는 단계(서버 idle_stage). 기다리지 않으면 null이다.
export type IdleStage = { phase: 'before' | 'after'; remaining_sec: number } | null

// 측정 화면의 한 줄: "시작 전 유휴 · 남은 30초"
export function idleStageText(stage: IdleStage): string | null {
  if (stage === null) {
    return null
  }
  return `${stage.phase === 'before' ? '시작 전 유휴' : '종료 전 유휴'} · 남은 ${stage.remaining_sec}초`
}
