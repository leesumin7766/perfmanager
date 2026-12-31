// 측정 시작 요청 만들기. 측정 탭의 양식과 맵의 측정 시작이 함께 쓴다.
// 연결되지 않은 장비가 있어도 막지 않는다. 비밀번호를 비우면 그 장비는 연결하지 않고 측정한다.

import type { Device, RunCreate } from './api'
import { needsSetup, usesPassword } from './map'
import { IDLE_AFTER_LABEL, IDLE_BEFORE_LABEL, parseIdle } from './idle'

// 비밀번호를 물을 장비: 접속 정보(주소, 계정)가 있는 비밀번호 장비만 묻는다.
function asksPassword(device: Device): boolean {
  return usesPassword(device) && !needsSetup(device)
}

export type RunFormValues = {
  name: string
  intervalText: string
  timed: boolean
  minutes: string
  seconds: string
  idleBeforeText?: string // 작업 전후 유휴(초). 없으면 0이다
  idleAfterText?: string
}

type RunBuild = { ok: true; body: RunCreate } | { ok: false; error: string }

export const NO_DEVICE_MESSAGE = '측정할 장비를 고르세요.'

// 고른 장비 가운데 비밀번호를 쓰는 장비의 비밀번호를 요청 형식으로 모은다. 비운 것은 보내지 않는다.
export function passwordsToSend(chosen: Device[], passwords: Record<number, string>): Record<string, string> {
  const out: Record<string, string> = {}
  for (const device of chosen) {
    const value = passwords[device.id] ?? ''
    if (asksPassword(device) && value !== '') {
      out[String(device.id)] = value
    }
  }
  return out
}

// 측정 이름, 간격, 시간, 고른 장비, 비밀번호와 작업을 한 요청으로 만든다. 문제가 있으면 한국어 문장을 돌려준다.
// 작업(LLM, 부하)이 있으면 장비를 고르지 않아도 된다.
// 측정을 시작하기 전에 고칠 것을 모두 돌려준다. 문장은 예전 것과 같다. deviceCount는 고른 장비 수(이 PC 포함).
export function runProblems(form: RunFormValues, deviceCount: number, hasJob: boolean): string[] {
  const problems: string[] = []
  if (form.name.trim() === '') {
    problems.push('측정 이름을 입력하세요.')
  }
  if (!hasJob && deviceCount === 0) {
    problems.push(NO_DEVICE_MESSAGE)
  }
  const intervalSec = Number(form.intervalText)
  const intervalOk = Number.isInteger(intervalSec) && intervalSec >= 1 && intervalSec <= 60
  if (!intervalOk) {
    problems.push('측정 간격은 1초부터 60초까지 입력하세요.')
  }
  if (form.timed) {
    const durationSec = Number(form.minutes) * 60 + Number(form.seconds)
    if (!Number.isInteger(durationSec) || durationSec < 1 || durationSec > 86400) {
      problems.push('측정 시간은 1초부터 24시간까지 입력하세요.')
    } else if (intervalOk && durationSec < intervalSec) {
      problems.push('측정 시간은 측정 간격보다 길어야 합니다.')
    }
  }
  const idle = idleValuesOf(form)
  if (!idle.beforeOk) {
    problems.push(idle.beforeError)
  }
  if (!idle.afterOk) {
    problems.push(idle.afterError)
  }
  if (idle.beforeOk && idle.afterOk && (idle.before > 0 || idle.after > 0)) {
    if (!hasJob) {
      problems.push('유휴 시간은 부하나 LLM 측정에서만 쓸 수 있습니다.')
    }
    if (form.timed) {
      problems.push('유휴 시간은 측정 시간 지정과 함께 쓸 수 없습니다.')
    }
  }
  return problems
}

// 두 유휴 칸의 값. 검사를 통과하지 못한 칸은 0으로 보고, 시작은 runProblems가 막는다.
function idleValuesOf(form: RunFormValues) {
  const before = parseIdle(form.idleBeforeText ?? '', IDLE_BEFORE_LABEL)
  const after = parseIdle(form.idleAfterText ?? '', IDLE_AFTER_LABEL)
  return {
    before: before.ok ? before.value : 0,
    after: after.ok ? after.value : 0,
    beforeOk: before.ok,
    afterOk: after.ok,
    beforeError: before.ok ? '' : before.error,
    afterError: after.ok ? '' : after.error,
  }
}

export function buildRunBody(
  form: RunFormValues,
  chosen: Device[],
  passwords: Record<number, string>,
  job?: RunCreate['job'],
): RunBuild {
  const problems = runProblems(form, chosen.length, job !== undefined)
  if (problems.length > 0) {
    return { ok: false, error: problems[0] }
  }
  const name = form.name.trim()
  const intervalSec = Number(form.intervalText)
  let durationSec: number | undefined
  if (form.timed) {
    durationSec = Number(form.minutes) * 60 + Number(form.seconds)
  }
  const body: RunCreate = { name, device_ids: chosen.map((device) => device.id), interval_sec: intervalSec }
  if (durationSec !== undefined) {
    body.duration_sec = durationSec
  }
  const sent = passwordsToSend(chosen, passwords)
  if (Object.keys(sent).length > 0) {
    body.passwords = sent
  }
  if (job !== undefined) {
    body.job = job
  }
  // 유휴는 0이면 보내지 않는다(0일 때 요청은 지금과 같다)
  const idle = idleValuesOf(form)
  if (idle.before > 0) {
    body.idle_before_sec = idle.before
  }
  if (idle.after > 0) {
    body.idle_after_sec = idle.after
  }
  return { ok: true, body }
}

// 기본 측정 이름: 지금 시각. 예) 2026-12-28 10:30 측정
export function defaultRunName(date: Date): string {
  const pad = (value: number) => String(value).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(
    date.getMinutes(),
  )} 측정`
}

// 고른 장비가 비밀번호를 쓰는지 알려 준다: 비밀번호 칸을 보일지 정할 때 쓴다.
export function passwordDevices(chosen: Device[]): Device[] {
  return chosen.filter((device) => asksPassword(device))
}
