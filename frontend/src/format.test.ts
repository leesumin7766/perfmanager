import { describe, expect, it } from 'vitest'
import { dashIfEmpty, formatBytes, formatDiff, formatDuration, formatElapsedTick, formatLoadField, formatMetricValue, formatPercent, formatPercentChange, formatRate, formatResponseMs, formatSeconds, metricLabel, parseLocalTime, statusLabel, targetLabel } from './format'

// 사이클 11: 응답 시간 단위. 숫자 칸은 초 또는 ms, 표는 ms 정수(1ms 미만만 소수 둘째 자리).
describe('응답 시간 글자', () => {
  it('1000ms 이상은 초로 소수 둘째 자리, 미만은 ms 정수', () => {
    expect(formatResponseMs(2897.42)).toBe('2.90초')
    expect(formatResponseMs(1000)).toBe('1.00초')
    expect(formatResponseMs(999.4)).toBe('999ms')
    expect(formatResponseMs(999.6)).toBe('1.00초')
    expect(formatResponseMs(420)).toBe('420ms')
    expect(formatResponseMs(null)).toBe('-')
  })
})

describe('표의 밀리초', () => {
  it('정수에 쉼표를 찍고, 1ms 미만만 소수 둘째 자리', () => {
    expect(formatLoadField('p95', 6840)).toBe('6,840')
    expect(formatLoadField('avg', 676.06)).toBe('676')
    expect(formatLoadField('max', 2897.42)).toBe('2,897')
    expect(formatLoadField('median', 0.5)).toBe('0.50')
    expect(formatLoadField('p99', null)).toBe('-')
  })
  it('요청 수와 실패율은 지금과 같다', () => {
    expect(formatLoadField('count', 3100)).toBe('3,100')
    expect(formatLoadField('failure_percent', 3.2)).toBe('3.2%')
  })
})

describe('사용률', () => {
  it('소수점 한 자리와 %를 붙인다', () => {
    expect(formatPercent(37.46)).toBe('37.5%')
    expect(formatPercent(0)).toBe('0.0%')
  })
  it('값이 없으면 -', () => {
    expect(formatPercent(null)).toBe('-')
    expect(formatPercent(undefined)).toBe('-')
  })
})

describe('바이트와 속도', () => {
  it('1024 단위로 나누고 소수점 한 자리를 쓴다', () => {
    expect(formatBytes(512)).toBe('512.0 B')
    expect(formatBytes(1024)).toBe('1.0 KB')
    expect(formatBytes(1536)).toBe('1.5 KB')
    // 8329084928 / 1024 / 1024 / 1024 = 7.7568… → 7.8
    expect(formatBytes(8329084928)).toBe('7.8 GB')
  })
  it('속도는 뒤에 /s가 붙는다', () => {
    // 2048000 / 1024 = 2000, 2000 / 1024 = 1.953125 → 2.0
    expect(formatRate(2048000)).toBe('2.0 MB/s')
  })
  it('값이 없으면 -', () => {
    expect(formatRate(null)).toBe('-')
  })
})

describe('길이', () => {
  it('1시간 2분 3초 형식', () => {
    expect(formatDuration(3723)).toBe('1시간 2분 3초')
  })
  it('시간이 없으면 분과 초만', () => {
    expect(formatDuration(65)).toBe('1분 5초')
    expect(formatDuration(59)).toBe('59초')
  })
  it('시간이 있으면 분이 0이어도 쓴다', () => {
    expect(formatDuration(3600)).toBe('1시간 0분 0초')
  })
  it('0초와 음수', () => {
    expect(formatDuration(0)).toBe('0초')
    expect(formatDuration(-5)).toBe('0초')
  })
})

describe('상태와 빈 값', () => {
  it('글자로 상태를 보여 준다', () => {
    expect(statusLabel('running')).toBe('측정 중')
    expect(statusLabel('completed')).toBe('완료')
    expect(statusLabel('failed')).toBe('실패')
  })
  it('빈 값은 -', () => {
    expect(dashIfEmpty(null)).toBe('-')
    expect(dashIfEmpty('')).toBe('-')
    expect(dashIfEmpty(0)).toBe('0')
  })
})

describe('시각 읽기', () => {
  it('YYYY-MM-DD HH:MM:SS를 현지 시각으로 읽는다', () => {
    const moment = parseLocalTime('2026-12-26 10:00:01')
    expect(moment).not.toBeNull()
    expect(moment?.getFullYear()).toBe(2026)
    expect(moment?.getMonth()).toBe(11)
    expect(moment?.getHours()).toBe(10)
    expect(moment?.getSeconds()).toBe(1)
  })
  it('형식이 다르면 null', () => {
    expect(parseLocalTime('2026-12-26')).toBeNull()
  })
})

describe('지표 이름', () => {
  it('코드 대신 한국어로 보여 준다', () => {
    expect(metricLabel('cpu_percent')).toBe('CPU 사용률')
    expect(metricLabel('net_sent_bytes_per_sec')).toBe('네트워크 송신')
    expect(metricLabel('unknown_metric')).toBe('unknown_metric')
  })
})

describe('결과 화면 표시', () => {
  it('장비 종류를 이름 뒤에 붙이고 perfmanager는 따로 적는다', () => {
    expect(targetLabel({ name: 'PC', kind: 'windows' })).toBe('PC (Windows)')
    expect(targetLabel({ name: 'DB', kind: 'linux' })).toBe('DB (Linux)')
    expect(targetLabel({ name: 'perfmanager', kind: 'self' })).toBe('perfmanager 자체 사용량')
  })
  it('통계 값은 지표 형식으로, 없으면 -', () => {
    expect(formatMetricValue('cpu_percent', 37.5)).toBe('37.5%')
    expect(formatMetricValue('disk_read_bytes_per_sec', 2048)).toBe('2.0 KB/s')
    expect(formatMetricValue('cpu_percent', undefined)).toBe('-')
    expect(formatMetricValue('cpu_percent', null)).toBe('-')
  })
})

describe('차이와 증감률 표시', () => {
  it('사용률 차이는 %p이고 부호를 붙인다', () => {
    expect(formatDiff('cpu_percent', 12.345)).toBe('+12.3%p')
    expect(formatDiff('cpu_percent', -3.26)).toBe('-3.3%p')
  })
  it('반올림해서 0이면 부호를 붙이지 않는다(-0.0 아님)', () => {
    expect(formatDiff('cpu_percent', -0.04)).toBe('0.0%p')
    expect(formatDiff('disk_read_bytes_per_sec', 0.0001)).toBe('0.0 B/s')
  })
  it('바이트 차이는 절대값으로 단위를 고르고 부호를 붙인다', () => {
    expect(formatDiff('disk_read_bytes_per_sec', -1048576)).toBe('-1.0 MB/s')
    expect(formatDiff('disk_read_bytes_per_sec', 2048)).toBe('+2.0 KB/s')
  })
  it('없으면 -', () => {
    expect(formatDiff('cpu_percent', null)).toBe('-')
    expect(formatPercentChange(null)).toBe('-')
  })
  it('증감률 부호와 반올림 0', () => {
    expect(formatPercentChange(12.34)).toBe('+12.3%')
    expect(formatPercentChange(-30)).toBe('-30.0%')
    expect(formatPercentChange(-0.04)).toBe('0.0%')
  })
})

describe('가로축 경과 시간 눈금', () => {
  it('0인 앞뒤 단위를 뺀 짧은 형식', () => {
    expect(formatElapsedTick(0)).toBe('0초')
    expect(formatElapsedTick(30)).toBe('30초')
    expect(formatElapsedTick(60)).toBe('1분')
    expect(formatElapsedTick(90)).toBe('1분 30초')
    expect(formatElapsedTick(7200)).toBe('2시간')
    expect(formatElapsedTick(9000)).toBe('2시간 30분')
  })
  it('가운데 0인 단위는 남긴다', () => {
    expect(formatElapsedTick(3601)).toBe('1시간 0분 1초')
  })
  it('마우스 값은 기존의 자세한 형식을 그대로 쓴다', () => {
    expect(formatDuration(7200)).toBe('2시간 0분 0초')
  })
})


describe('LLM 표시 형식', () => {
  it('초 단위는 10초 미만이면 소수 둘째 자리', () => {
    expect(formatSeconds(0.0185)).toBe('0.02초')
    expect(formatSeconds(12.345)).toBe('12.3초')
    expect(formatSeconds(null)).toBe('-')
  })
  it('LLM 지표의 값 표시와 이름', () => {
    expect(formatMetricValue('llm_tokens_per_sec', 6.2)).toBe('6.2 토큰/초')
    expect(formatMetricValue('llm_output_tokens', 9)).toBe('9개')
    expect(formatMetricValue('llm_total_sec', 1.02)).toBe('1.02초')
    expect(metricLabel('llm_first_token_sec')).toBe('첫 글자까지')
  })
  it('LLM 대상은 kind를 LLM으로 적는다', () => {
    expect(targetLabel({ name: '모델A', kind: 'llm' })).toBe('모델A (LLM)')
  })
})

describe('대상 이름 표시: 종류마다 따로, 모르는 종류는 Linux로 보지 않는다', () => {
  it('부하 대상은 부하 도구, LLM 모델은 LLM으로 보인다', () => {
    expect(targetLabel({ name: '로그인 시나리오', kind: 'load' })).toBe('로그인 시나리오 (부하 도구)')
    expect(targetLabel({ name: '모델A', kind: 'llm' })).toBe('모델A (LLM)')
  })

  it('장비와 perfmanager는 그대로다', () => {
    expect(targetLabel({ name: 'PC', kind: 'windows' })).toBe('PC (Windows)')
    expect(targetLabel({ name: 'DB', kind: 'linux' })).toBe('DB (Linux)')
    expect(targetLabel({ name: 'perfmanager', kind: 'self' })).toBe('perfmanager 자체 사용량')
  })

  it('모르는 종류는 Linux가 아니라 그 종류로 보인다', () => {
    expect(targetLabel({ name: '이상한 것', kind: 'mystery' })).toBe('이상한 것 (mystery)')
    expect(targetLabel({ name: '빈 종류', kind: '' })).toBe('빈 종류 (알 수 없는 종류)')
  })
})
