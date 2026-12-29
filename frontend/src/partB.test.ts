// 28단계 파트 B의 순수 판단 테스트: 오류 문장의 칸, 고급 설정, 요약, 목록 찾기와 거르기와 정렬.
import { describe, expect, it } from 'vitest'
import { NO_DEVICE_MESSAGE } from './runRequest'
import { fieldOfError, inAdvanced, summaryLine } from './startForm'
import { durationOf, filterRuns, matchesKind, nextRunSort, pruneSelection, sortRuns, type RunRow } from './runListRules'

describe('오류 문장을 칸에 잇기', () => {
  it('측정 양식의 문장은 그 칸으로 간다', () => {
    expect(fieldOfError('측정 이름을 입력하세요.')).toBe('name')
    expect(fieldOfError('측정 간격은 1초부터 60초까지 입력하세요.')).toBe('interval')
    expect(fieldOfError('측정 시간은 1초부터 24시간까지 입력하세요.')).toBe('duration')
    expect(fieldOfError('측정 시간은 측정 간격보다 길어야 합니다.')).toBe('duration')
    expect(fieldOfError(NO_DEVICE_MESSAGE)).toBe('devices')
  })

  it('부하와 LLM 문장은 그 칸으로 간다', () => {
    expect(fieldOfError('도구 경로(k6.exe 파일)를 입력하세요.')).toBe('toolPath')
    expect(fieldOfError('도구 경로(JMeter 폴더)를 입력하세요.')).toBe('toolPath')
    expect(fieldOfError('이 PC에 k6가 없습니다. "내려받기"를 누르세요.')).toBe('tool')
    expect(fieldOfError('시나리오 파일 경로를 입력하세요.')).toBe('script')
    expect(fieldOfError('시나리오 파일을 찾을 수 없습니다.')).toBe('script')
    expect(fieldOfError('변수 이름을 입력하세요. 값만 있는 행은 이름이 있어야 보낼 수 있습니다.')).toBe('variables')
    expect(fieldOfError("변수 'pswd'의 값이 비어 있습니다. 비워 두려면 '결과에서 가리기'를 끄세요.")).toBe('variables')
    expect(fieldOfError('부하를 줘도 되는 대상인지 확인하세요.')).toBe('confirm')
    expect(fieldOfError('모델을 하나 이상 고르세요.')).toBe('model')
    expect(fieldOfError('질문은 1개부터 10개까지 입력하세요.')).toBe('prompt')
    expect(fieldOfError('답변 제한 시간은 10초부터 600초까지 입력하세요.')).toBe('timeout')
    expect(fieldOfError('최대 출력 토큰은 1부터 32,768까지 입력하세요.')).toBe('maxTokens')
    expect(fieldOfError('반복 횟수는 1부터 20까지 입력하세요.')).toBe('repeat')
    // 이름에 다른 칸의 말이 들어 있어도 헷갈리지 않는다
    expect(fieldOfError("모델 '외부 서버 모델'의 API 키를 입력하세요.")).toBe('key')
    expect(fieldOfError("변수 '측정 시간'의 값이 비어 있습니다. 비워 두려면 '결과에서 가리기'를 끄세요.")).toBe('variables')
    expect(fieldOfError('동시 접속자 수는 1부터 1000까지의 정수로 입력하세요.')).toBe('users')
    expect(fieldOfError('시험 시간은 1초부터 86400초까지의 정수로 입력하세요.')).toBe('seconds')
    expect(fieldOfError('쉬는 시간은 0초부터 60초까지 입력하세요.')).toBe('think')
    expect(fieldOfError('외부 서버로 질문을 보내도 된다는 확인이 필요합니다.')).toBe('external')
    expect(fieldOfError('주소는 http:// 또는 https://로 시작해야 하고 공백이 없어야 합니다.')).toBe('url')
    expect(fieldOfError('대상 이름이 너무 깁니다.')).toBe('target')
  })

  it('알 수 없는 문장은 칸이 없다(위쪽 알림에 둔다)', () => {
    expect(fieldOfError('서버가 알 수 없는 응답을 보냈습니다.')).toBeNull()
  })

  it('고급 설정 안의 칸을 알린다', () => {
    expect(inAdvanced('interval')).toBe(true)
    expect(inAdvanced('toolPath')).toBe(true)
    expect(inAdvanced('maxTokens')).toBe(true)
    expect(inAdvanced('target')).toBe(true)
    expect(inAdvanced('name')).toBe(false)
    expect(inAdvanced('devices')).toBe(false)
  })
})

describe('요약 한 줄', () => {
  it('장비 수와 끝내는 방식', () => {
    expect(summaryLine(2, false, '', '')).toBe('장비 2대 · 직접 종료')
    expect(summaryLine(2, true, '10', '0')).toBe('장비 2대 · 10분')
    expect(summaryLine(1, true, '0', '8')).toBe('장비 1대 · 8초')
    expect(summaryLine(0, false, '', '')).toBe('직접 종료')
  })
})

const RUNS: RunRow[] = [
  { id: 3, name: '야간 부하', status: 'completed', job_type: 'load', started_at: '2026-12-30 01:00:00', ended_at: '2026-12-30 01:10:00' },
  { id: 2, name: 'Server A', status: 'running', job_type: null, started_at: '2026-12-29 09:00:00', ended_at: null },
  { id: 1, name: 'llm 비교', status: 'failed', job_type: 'llm', started_at: '2026-12-28 08:00:00', ended_at: '2026-12-28 08:02:00' },
]

describe('측정 목록: 종류 거르기와 찾기', () => {
  it('종류별로 거른다. 작업이 없으면 장비만이다', () => {
    expect(matchesKind(RUNS[1], 'devices')).toBe(true)
    expect(matchesKind(RUNS[0], 'devices')).toBe(false)
    expect(filterRuns(RUNS, '', 'llm').map((run) => run.id)).toEqual([1])
    expect(filterRuns(RUNS, '', 'all')).toHaveLength(3)
  })

  it('이름을 대소문자 무시로 찾는다. 찾기와 거르기는 함께 건다', () => {
    expect(filterRuns(RUNS, 'server', 'all').map((run) => run.id)).toEqual([2])
    expect(filterRuns(RUNS, '  부하 ', 'all').map((run) => run.id)).toEqual([3])
    expect(filterRuns(RUNS, '부하', 'llm')).toEqual([])
  })
})

describe('측정 목록: 정렬', () => {
  it('머리글을 누르는 차례는 오름, 내림, 정렬 없음', () => {
    expect(nextRunSort(null, 'name')).toEqual({ key: 'name', dir: 'asc' })
    expect(nextRunSort({ key: 'name', dir: 'asc' }, 'name')).toEqual({ key: 'name', dir: 'desc' })
    expect(nextRunSort({ key: 'name', dir: 'desc' }, 'name')).toBeNull()
    expect(nextRunSort({ key: 'name', dir: 'desc' }, 'started')).toEqual({ key: 'started', dir: 'asc' })
  })

  it('시작 시각과 걸린 시간으로 정렬한다. 빈 값은 방향과 관계없이 뒤에 간다', () => {
    expect(sortRuns(RUNS, { key: 'started', dir: 'asc' }).map((run) => run.id)).toEqual([1, 2, 3])
    expect(sortRuns(RUNS, { key: 'started', dir: 'desc' }).map((run) => run.id)).toEqual([3, 2, 1])
    expect(sortRuns(RUNS, { key: 'duration', dir: 'asc' }).map((run) => run.id)).toEqual([1, 3, 2])
    expect(sortRuns(RUNS, { key: 'duration', dir: 'desc' }).map((run) => run.id)).toEqual([3, 1, 2])
  })

  it('이름은 한국어 순서로 정렬하고, 정렬하지 않으면 받은 순서다', () => {
    expect(sortRuns(RUNS, { key: 'name', dir: 'asc' }).map((run) => run.name)).toEqual(['llm 비교', 'Server A', '야간 부하'].sort((a, b) => a.localeCompare(b, 'ko-KR')))
    expect(sortRuns(RUNS, null)).toBe(RUNS)
  })

  it('걸린 시간은 끝나지 않은 측정에는 없다', () => {
    expect(durationOf(RUNS[0])).toBe(600)
    expect(durationOf(RUNS[1])).toBeNull()
  })
})

describe('고른 줄 정리', () => {
  it('거르기로 숨은 줄은 고른 것에서 뺀다. 고른 순서는 그대로다', () => {
    expect(pruneSelection([3, 1, 2], [1, 3])).toEqual([3, 1])
    expect(pruneSelection([2], [1, 3])).toEqual([])
  })
})
