// 화면 다듬기(13단계)에서 쓰는 판단. 계산은 여기나 format.ts, series.ts에 두고 화면 코드에서는 하지 않는다.
import type { LoadResult, MetricSummary, RunStats } from './api'
import { formatCount, formatLoadField, formatMetricValue, formatPercent, formatSeconds } from './format'

// ---- 탭: 키보드 좌우 화살표, Home, End ----

// 누른 키에 따라 옮겨 갈 탭 번호. 옮기지 않으면 현재 번호다. 끝에서 오른쪽은 처음으로 돈다.
export function nextTabIndex(count: number, current: number, key: string): number {
  if (count <= 0) {
    return 0
  }
  switch (key) {
    case 'ArrowRight':
      return (current + 1) % count
    case 'ArrowLeft':
      return (current - 1 + count) % count
    case 'Home':
      return 0
    case 'End':
      return count - 1
    default:
      return current
  }
}

// ---- 장비 상태 표를 접을지 ----

type TargetLike = { kind: string; status: string; error: string | null; missing_metrics: string[] }

// 모두 완료이고 오류와 빠진 항목이 없으면 접어서 한 줄로 보인다. 하나라도 문제가 있으면 펼쳐 둔다.
export function targetSummary(targets: TargetLike[]): { collapsed: boolean; text: string } {
  if (targets.length === 0) {
    return { collapsed: false, text: '' }
  }
  const allOk = targets.every((target) => target.status === 'completed' && target.error === null && target.missing_metrics.length === 0)
  const devices = targets.filter((target) => target.kind === 'windows' || target.kind === 'linux').length
  const text = devices > 0 ? `장비 ${devices}대 모두 정상` : `측정 대상 ${targets.length}개 모두 정상`
  return { collapsed: allOk, text }
}

// ---- 요약 숫자: 이미 있는 값만 쓴다. 새로 계산하지 않는다 ----

export type SummaryItem = { label: string; value: string }

// 장비마다 CPU와 메모리의 평균과 최대. 값이 없는 지표는 빼고, 장비 순서는 주어진 순서다.
export function deviceSummaryItems(devices: { name: string; metrics: Record<string, MetricSummary> }[]): SummaryItem[] {
  const items: SummaryItem[] = []
  for (const device of devices) {
    const cpu = device.metrics['cpu_percent']
    if (cpu !== undefined) {
      items.push({ label: `${device.name} CPU 평균`, value: formatPercent(cpu.avg) })
      items.push({ label: `${device.name} CPU 최대`, value: formatPercent(cpu.max) })
    }
    const memory = device.metrics['mem_percent']
    if (memory !== undefined) {
      items.push({ label: `${device.name} 메모리 평균`, value: formatPercent(memory.avg) })
      items.push({ label: `${device.name} 메모리 최대`, value: formatPercent(memory.max) })
    }
  }
  return items
}

// 부하: 요청 수, 초당 요청 수, 95백분위, 실패율. 결과가 없으면 아무것도 보이지 않는다.
export function loadSummaryItems(result: LoadResult | null): SummaryItem[] {
  if (result === null) {
    return []
  }
  const overall = result.overall
  const groups = result.groups ?? []
  // 묶음이 있으면 나머지 칸은 개별 요청의 값이다. 묶음이 하나면 그 평균을 맨 앞에 보인다.
  // 묶음이 둘 이상이면 묶음을 합친 평균은 만들지 않는다(묶음마다 인원이 달라 뜻이 없다).
  const grouped = groups.length > 0
  const items: SummaryItem[] = []
  if (groups.length === 1) {
    items.push({ label: `묶음 평균(ms) · ${groups[0].name}`, value: formatLoadField('avg', groups[0].avg) })
  }
  items.push(
    { label: grouped ? '개별 요청 수' : '요청 수', value: formatLoadField('count', overall.count) },
    { label: grouped ? '초당 개별 요청 수' : '초당 요청 수', value: formatCount(overall.rps) },
    { label: grouped ? '개별 요청 95백분위 응답 시간(ms)' : '95백분위 응답 시간(ms)', value: formatLoadField('p95', overall.p95) },
    { label: grouped ? '개별 요청 실패율' : '실패율', value: formatLoadField('failure_percent', overall.failure_percent) },
  )
  return items
}

// LLM: 모델마다 전체 응답 시간 평균과 생성 속도 평균.
export function llmSummaryItems(models: { name: string }[], stats: RunStats | null): SummaryItem[] {
  if (stats === null) {
    return []
  }
  const items: SummaryItem[] = []
  for (const model of models) {
    const metrics = stats.targets.find((target) => target.name === model.name)?.metrics ?? {}
    const total = metrics['llm_total_sec']
    if (total !== undefined) {
      items.push({ label: `${model.name} 전체 응답 평균`, value: formatSeconds(total.avg) })
    }
    const rate = metrics['llm_tokens_per_sec']
    if (rate !== undefined) {
      items.push({ label: `${model.name} 생성 속도 평균`, value: formatMetricValue('llm_tokens_per_sec', rate.avg) })
    }
  }
  return items
}
