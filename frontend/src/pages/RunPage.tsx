import { useEffect, useState } from 'react'
import { api, type LlmAnswer, type RunInfo, type RunTarget } from '../api'
import { availableDeviceMetrics, availableLoadMetrics, overlayPlan } from '../load'
import { notStartedNote } from '../startCheck'
import { deviceSummaryItems, llmSummaryItems, loadSummaryItems, targetSummary, type SummaryItem } from '../ui'
import { routeHref } from '../route'
import { LineChart, type ChartLine } from '../components/Chart'
import { Crumbs, ErrorText, HomeLink } from '../components/common'
import { ResultGraphs } from '../components/ResultGraphs'
import { ExportButton } from '../components/ExportButton'
import { ResultStats } from '../components/ResultStats'
import { LlmProgress } from '../components/LlmProgress'
import { LlmResult } from '../components/LlmResult'
import { LoadLive } from '../components/LoadLive'
import { LoadResult } from '../components/LoadResult'
import { isLoadRun } from '../load'
import { useAnswers } from '../components/useAnswers'
import { useNow } from '../components/useNow'
import { useLiveRun, type SeriesStore } from '../components/useLiveRun'
import { dashIfEmpty, formatDuration, metricLabel, parseLocalTime, statusLabel, targetLabel } from '../format'
import { useFetch } from '../hooks'
import { isNotStarted, measuredTargets, missingCell, targetStateLabel } from '../runTargets'
import { joinLines, orderTargets, toLine, WINDOWS_METRICS } from '../series'
import { stopView } from '../stopState'
import type { TargetState } from '../llm'

function seconds(text: string | null): number | null {
  const moment = text ? parseLocalTime(text) : null
  return moment ? moment.getTime() / 1000 : null
}

// 장비별 상태와 오류. 종류와 상관없이 같은 표를 쓴다.
// 모두 완료이고 오류와 빠진 항목이 없으면 접어서 한 줄로 보인다. 하나라도 문제가 있으면 펼쳐져 있다.
function TargetTable({ targets }: { targets: RunTarget[] }) {
  const summary = targetSummary(targets)
  return (
    <details className="section-gap" open={!summary.collapsed}>
      <summary>{summary.collapsed ? summary.text : '장비와 대상의 상태'}</summary>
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
                <td className="long">{targetLabel(target)}</td>
                <td>
                  <span className={`status status-${target.status}${isNotStarted(target) ? ' not-started' : ''}`}>
                    {targetStateLabel(target)}
                  </span>
                </td>
                <td className="long">{dashIfEmpty(target.error)}</td>
                <td className="long">
                  {missingCell(target, target.missing_metrics.map(metricLabel))}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  )
}

// 요약 숫자: 한 줄에 최대 네 칸. 이미 있는 값만 보인다.
function SummaryNumbers({ items }: { items: SummaryItem[] }) {
  if (items.length === 0) {
    return null
  }
  return (
    <div className="summary-grid">
      {items.map((item) => (
        <div key={item.label} className="summary-item">
          <div className="metric-label">{item.label}</div>
          <div className="metric">{item.value}</div>
        </div>
      ))}
    </div>
  )
}

// 위치 표시: 프로젝트 목록 / 프로젝트 이름 / 측정 이름
function RunCrumbs({ info }: { info: RunInfo }) {
  useEffect(() => {
    // 측정 중이면 탭 제목에 상태를 넣는다
    document.title = `${info.name}${info.status === 'running' ? ' (측정 중)' : ''} - perfmanager`
  }, [info.name, info.status])
  const project = useFetch(`project-name:${info.project_id}`, (_signal) => api.getProject(info.project_id))
  const projectName = project.data?.name ?? '프로젝트'
  return (
    <Crumbs
      items={[
        { label: '프로젝트 목록', href: routeHref({ name: 'home' }) },
        { label: projectName, href: routeHref({ name: 'project', id: info.project_id }) },
        { label: info.name },
      ]}
    />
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
  const windows = measuredTargets(info.targets).filter((target) => target.kind === 'windows')

  return (
    <>
      <RunCrumbs info={info} />
      <div className="run-head">
      <div>
      <h1>{info.name}</h1>
      <p>
        상태: {info.stopping || stopBusy ? '종료 중' : statusLabel(info.status)}
        {notStartedNote(info.not_started_devices) !== null && ` · ${notStartedNote(info.not_started_devices)}`} · 시작{' '}
        {dashIfEmpty(info.started_at)}
        {info.stopping || stopBusy
          ? null
          : <> · 경과 {durationOf(info, now)}{remaining !== null ? ` · 자동 종료까지 ${remaining}` : ' · 직접 종료'} · 간격 {info.interval_sec}초</>}
      </p>
      </div>
      <div className="run-actions">
      {view === 'idle' && (
        <button type="button" className="danger" onClick={() => onStop(false)}>
          측정 종료
        </button>
      )}
      </div>
      </div>

      {view === 'fetching' && <p role="status">결과를 가져오는 중입니다. 최대 5분까지 걸릴 수 있습니다.</p>}
      {view === 'idle' && <ErrorText message={stopError} />}

      {view === 'failed' && (
        <div className="warning">
          <ErrorText message={message} />
          <p>가져오지 못한 Linux 값은 아직 저장되지 않았습니다. 다시 종료하거나, 포기하고 끝낼 수 있습니다.</p>
          <button type="button" className="primary" onClick={() => onStop(false)} disabled={stopBusy}>
            다시 종료
          </button>{' '}
          {confirmForce ? (
            <span className="confirm">
              <span>가져오지 못한 Linux 값은 저장되지 않습니다. 포기하고 끝낼까요?</span>{' '}
              <button type="button" className="danger" onClick={() => { setConfirmForce(false); onStop(true) }} disabled={stopBusy}>
                포기하고 끝내기 확인
              </button>{' '}
              <button type="button" onClick={() => setConfirmForce(false)}>
                취소
              </button>
            </span>
          ) : (
            <button type="button" className="danger" onClick={() => setConfirmForce(true)} disabled={stopBusy}>
              포기하고 끝내기
            </button>
          )}
        </div>
      )}

      <TargetTable targets={info.targets} />

      {info.job?.type === 'llm' && <LiveLlm info={info} />}
      {isLoadRun(info.job) && <LoadLive info={info} />}

      {windows.length > 0 && (
        <div className="graph-grid">
          <Charts series={series} targets={windows.map((target) => target.name)} intervalSec={info.interval_sec} />
        </div>
      )}
      {info.targets.some((target) => target.kind === 'linux') && (
        <p className="note">Linux 값은 측정이 끝나면 표시됩니다.</p>
      )}
    </>
  )
}

// 대상 이름으로 상태를 찾는다. LLM 대상의 이름은 모델 이름이다.
function targetStates(targets: RunTarget[]): Record<string, TargetState> {
  return Object.fromEntries(targets.map((target) => [target.name, { status: target.status, error: target.error }]))
}

// 진행 중인 LLM 작업: 답변을 3초마다 읽는다.
function LiveLlm({ info }: { info: RunInfo }) {
  const { answers, error } = useAnswers(info.id, true)
  const models = (info.job?.models ?? []).map((model) => model.name)
  const prompts = info.job?.prompts ?? []
  const repeat = info.job?.repeat ?? 1
  return (
    <>
      <ErrorText message={error} />
      <LlmProgress answers={answers} models={models} prompts={prompts} repeat={repeat} total={models.length * prompts.length * repeat} targets={targetStates(info.targets)} />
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
            <LineChart data={data} lines={lines} percent={metric.endsWith('_percent')} label={`${metricLabel(metric)} 그래프`} />
          </section>
        )
      })}
    </>
  )
}

// 끝난 측정 화면: 상태와 시각, 요약 숫자, 장비별 상태와 오류, 통계 표, 측정 공백, 그래프.
// 장비 순서는 프로젝트에 등록한 순서이고 perfmanager 자체 사용량은 맨 뒤다.
function ResultView({ info }: { info: RunInfo }) {
  const now = useNow()
  const devices = useFetch(`devices:${info.project_id}`, (signal) => api.listDevices(info.project_id, signal))
  const stats = useFetch(`stats:${info.id}`, (signal) => api.getStats(info.id, signal))
  // 작업이 없는 측정은 답변을 읽지 않는다.
  const llm = info.job?.type === 'llm' ? info.job : null
  const answers = useFetch(`answers:${info.id}`, (signal) =>
    llm ? api.listAnswers(info.id, signal) : Promise.resolve([] as LlmAnswer[]),
  )
  const [showDeviceGraphs, setShowDeviceGraphs] = useState(false)
  const load = info.job?.type === 'load'
  const targets = orderTargets(info.targets, (devices.data ?? []).map((device) => device.name))
  // 장비 통계와 그래프에는 장비만 넣는다. LLM 모델과 부하 대상은 따로 보인다.
  const deviceTargets = measuredTargets(targets).filter((target) => target.kind !== 'llm' && target.kind !== 'load')
  const loadTarget = targets.find((target) => target.kind === 'load')
  const modelNames = (llm?.models ?? []).map((model) => model.name)
  const deviceNames = deviceTargets.filter((target) => target.kind === 'windows' || target.kind === 'linux').map((target) => target.name)
  // 겹쳐 보기에 부하 그래프나 장비 그래프가 나오면, 아래의 장비 그래프는 접어 둔다.
  const plan =
    load && stats.data !== null
      ? overlayPlan({
          loadMetrics: availableLoadMetrics(stats.data, loadTarget?.name ?? null),
          deviceMetrics: availableDeviceMetrics(stats.data, deviceNames),
          hasDevices: deviceNames.length > 0,
        })
      : null
  const overlayShown = plan !== null && (plan.showLoad || plan.showDevices)
  const statsByName = stats.data?.targets ?? []
  const summary: SummaryItem[] = [
    ...deviceSummaryItems(
      deviceTargets
        .filter((target) => target.kind === 'windows' || target.kind === 'linux')
        .map((target) => ({ name: target.name, metrics: statsByName.find((item) => item.name === target.name)?.metrics ?? {} })),
    ),
    ...loadSummaryItems(info.job_result ?? null),
    ...llmSummaryItems(llm?.models ?? [], stats.data),
  ]
  return (
    <>
      <RunCrumbs info={info} />
      <div className="run-head">
        <div>
          <h1>{info.name}</h1>
          <p>
            상태: <span className={`status status-${info.status}`}>{statusLabel(info.status)}</span>
            {notStartedNote(info.not_started_devices) !== null && (
              <span className="badge">{notStartedNote(info.not_started_devices)}</span>
            )}{' '}
            · 시작 {dashIfEmpty(info.started_at)} · 종료 {dashIfEmpty(info.ended_at)} ·
            걸린 시간 {durationOf(info, now)} · 간격 {info.interval_sec}초
          </p>
        </div>
        <div className="run-actions">
          <ExportButton key={info.id} runId={info.id} />
        </div>
      </div>
      <SummaryNumbers items={summary} />
      <TargetTable targets={targets} />
      {llm && (
        <LlmResult
          answers={answers}
          stats={stats}
          models={modelNames}
          prompts={llm.prompts ?? []}
          repeat={llm.repeat ?? 1}
          ollama={(llm.models ?? []).some((model) => model.api === 'ollama')}
          targets={targetStates(info.targets)}
        />
      )}
      {load && (
        <LoadResult info={info} loadTarget={loadTarget} deviceTargets={deviceTargets} stats={stats} />
      )}
      {deviceTargets.length === 0 ? (
        (llm || load) && <p className="note">이 측정에는 장비가 없어 장비 통계와 그래프가 없습니다.</p>
      ) : (
        <>
          <ResultStats targets={deviceTargets} stats={stats} />
          {overlayShown && (
            <div className="section-gap">
              <button type="button" aria-expanded={showDeviceGraphs} onClick={() => setShowDeviceGraphs(!showDeviceGraphs)}>
                {showDeviceGraphs ? '장비 그래프 접기' : '장비 그래프 모두 보기'}
              </button>
            </div>
          )}
          {(!overlayShown || showDeviceGraphs) && (
            <div className="graph-grid">
              <ResultGraphs
                info={info}
                targets={deviceTargets}
                stats={stats}
                answers={llm ? answers.data : null}
                models={modelNames}
              />
            </div>
          )}
        </>
      )}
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
    </>
  )
}
