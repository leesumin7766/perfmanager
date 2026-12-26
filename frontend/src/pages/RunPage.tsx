import { useState } from 'react'
import { api, type RunInfo, type RunTarget } from '../api'
import { LineChart, type ChartLine } from '../components/Chart'
import { HomeLink, ErrorText } from '../components/common'
import { ResultGraphs } from '../components/ResultGraphs'
import { ExportButton } from '../components/ExportButton'
import { ResultStats } from '../components/ResultStats'
import { useNow } from '../components/useNow'
import { useLiveRun, type SeriesStore } from '../components/useLiveRun'
import { dashIfEmpty, formatDuration, metricLabel, parseLocalTime, statusLabel, targetLabel } from '../format'
import { useFetch } from '../hooks'
import { joinLines, orderTargets, toLine, WINDOWS_METRICS } from '../series'
import { stopView } from '../stopState'

function seconds(text: string | null): number | null {
  const moment = text ? parseLocalTime(text) : null
  return moment ? moment.getTime() / 1000 : null
}

// 장비별 상태와 오류. 종류와 상관없이 같은 표를 쓴다.
function TargetTable({ targets }: { targets: RunTarget[] }) {
  return (
    <div className="table-wrap section-gap">
      <table>
        <thead>
          <tr>
            <th scope="col">대상</th>
            <th scope="col">상태</th>
            <th scope="col">오류</th>
            <th scope="col">측정하지 못한 항목</th>
          </tr>
        </thead>
        <tbody>
          {targets.map((target) => (
            <tr key={target.name}>
              <td>{targetLabel(target)}</td>
              <td>{statusLabel(target.status)}</td>
              <td>{dashIfEmpty(target.error)}</td>
              <td>{target.missing_metrics.length > 0 ? target.missing_metrics.map(metricLabel).join(', ') : '없음'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function durationOf(info: RunInfo, now: number): string {
  const started = seconds(info.started_at)
  if (started === null) {
    return '-'
  }
  const ended = seconds(info.ended_at)
  const end = info.status === 'running' ? now / 1000 : ended ?? started
  return formatDuration(end - started)
}

// 측정 중 화면: 상태, 경과, 장비, 종료 버튼, Windows 실시간 그래프.
function LiveView({
  info,
  series,
  stopBusy,
  stopError,
  onStop,
}: {
  info: RunInfo
  series: SeriesStore
  stopBusy: boolean
  stopError: string | null
  onStop: (force: boolean) => void
}) {
  const now = useNow()
  const [confirmForce, setConfirmForce] = useState(false)
  const view = stopView({ stopping: info.stopping, lastError: info.last_error, stopBusy })
  const message = stopError ?? info.last_error
  const started = seconds(info.started_at)
  const remaining =
    info.duration_sec !== null && started !== null
      ? formatDuration(Math.max(0, info.duration_sec - (now / 1000 - started)))
      : null
  const windows = info.targets.filter((target) => target.kind === 'windows')

  return (
    <>
      <h1>{info.name}</h1>
      <p>
        상태: {info.stopping || stopBusy ? '종료 중' : statusLabel(info.status)} · 시작 {dashIfEmpty(info.started_at)}
        {info.stopping || stopBusy
          ? null
          : <> · 경과 {durationOf(info, now)}{remaining !== null ? ` · 자동 종료까지 ${remaining}` : ' · 직접 종료'}</>}
      </p>

      {view === 'fetching' && <p role="status">결과를 가져오는 중입니다. 최대 5분까지 걸릴 수 있습니다.</p>}
      {view === 'idle' && (
        <button type="button" onClick={() => onStop(false)}>
          측정 종료
        </button>
      )}
      {view === 'idle' && <ErrorText message={stopError} />}

      {view === 'failed' && (
        <div className="warning">
          <ErrorText message={message} />
          <p>가져오지 못한 Linux 값은 아직 저장되지 않았습니다. 다시 종료하거나, 포기하고 끝낼 수 있습니다.</p>
          <button type="button" onClick={() => onStop(false)} disabled={stopBusy}>
            다시 종료
          </button>{' '}
          {confirmForce ? (
            <span className="confirm">
              <span>가져오지 못한 Linux 값은 저장되지 않습니다. 포기하고 끝낼까요?</span>{' '}
              <button type="button" onClick={() => { setConfirmForce(false); onStop(true) }} disabled={stopBusy}>
                포기하고 끝내기 확인
              </button>{' '}
              <button type="button" onClick={() => setConfirmForce(false)}>
                취소
              </button>
            </span>
          ) : (
            <button type="button" onClick={() => setConfirmForce(true)} disabled={stopBusy}>
              포기하고 끝내기
            </button>
          )}
        </div>
      )}

      <TargetTable targets={info.targets} />

      {windows.length > 0 && (
        <Charts series={series} targets={windows.map((target) => target.name)} intervalSec={info.interval_sec} />
      )}
      <p className="note">Linux 값은 측정이 끝나면 표시됩니다.</p>
    </>
  )
}

// Windows 장비마다 선 하나. 값이 있는 지표만 그래프를 그린다.
function Charts({
  series,
  targets,
  intervalSec,
}: {
  series: SeriesStore
  targets: string[]
  intervalSec: number
}) {
  const lines: ChartLine[] = targets.map((name, index) => ({ label: name, index }))
  return (
    <>
      {WINDOWS_METRICS.map((metric) => {
        const perTarget = series[metric] ?? {}
        if (!targets.some((name) => (perTarget[name] ?? []).length > 0)) {
          return null
        }
        const data = joinLines(targets.map((name) => toLine(perTarget[name] ?? [], intervalSec)))
        return (
          <section key={metric} className="section">
            <h2>{metricLabel(metric)}</h2>
            <LineChart data={data} lines={lines} percent={metric.endsWith('_percent')} />
          </section>
        )
      })}
    </>
  )
}

// 끝난 측정 화면: 상태와 시각, 장비별 상태와 오류, 통계 표, 측정 공백, 그래프.
// 장비 순서는 프로젝트에 등록한 순서이고 perfmanager 자체 사용량은 맨 뒤다.
function ResultView({ info }: { info: RunInfo }) {
  const now = useNow()
  const devices = useFetch(`devices:${info.project_id}`, (signal) => api.listDevices(info.project_id, signal))
  const stats = useFetch(`stats:${info.id}`, (signal) => api.getStats(info.id, signal))
  const targets = orderTargets(info.targets, (devices.data ?? []).map((device) => device.name))
  return (
    <>
      <h1>{info.name}</h1>
      <p>
        상태: {statusLabel(info.status)} · 시작 {dashIfEmpty(info.started_at)} · 종료 {dashIfEmpty(info.ended_at)} ·
        걸린 시간 {durationOf(info, now)} · 간격 {info.interval_sec}초
      </p>
      <ExportButton key={info.id} runId={info.id} />
      <TargetTable targets={targets} />
      <ResultStats targets={targets} stats={stats} />
      <ResultGraphs info={info} targets={targets} stats={stats} />
    </>
  )
}

export function RunPage({ id }: { id: number }) {
  const live = useLiveRun(id)
  if (!live.loaded) {
    return <p>불러오는 중입니다.</p>
  }
  if (!live.info) {
    return (
      <>
        <ErrorText message={live.error} />
        {!live.error && <p>아직 내용을 불러오지 못했습니다. 연결되면 자동으로 다시 읽습니다.</p>}
        <HomeLink />
      </>
    )
  }
  return (
    <>
      {live.info.status === 'running' ? (
        <LiveView
          info={live.info}
          series={live.series}
          stopBusy={live.stopBusy}
          stopError={live.stopError}
          onStop={(force) => void live.stop(force)}
        />
      ) : (
        <ResultView info={live.info} />
      )}
      <ErrorText message={live.error} />
      <HomeLink />
    </>
  )
}
