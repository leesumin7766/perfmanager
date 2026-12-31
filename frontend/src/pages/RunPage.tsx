// 측정 화면(28단계 파트 D). 측정 중과 끝난 뒤가 같은 배치다: 머리, 이름표 줄, 문제 알림, 숫자 칸, 탭.
// 탭은 주소의 view로 정한다(새로 고침과 뒤로 가기에서 남는다). 측정이 끝나도 화면을 새로 그리지 않아 탭과 스크롤이 튀지 않는다.
import { useEffect, useState } from 'react'
import { api, type LlmAnswer, type RunInfo, type RunStats, type RunTarget } from '../api'
import { messageOf } from '../errors'
import { SeriesBar } from '../components/SeriesBar'
import { availableDeviceMetrics, availableLoadMetrics, isLoadRun, overlayPlan, simpleText } from '../load'
import { notStartedNote } from '../startCheck'
import { deviceSummaryItems, llmSummaryItems, loadSummaryItems, type SummaryItem } from '../ui'
import { routeHref } from '../route'
import { isFresh, kpiLimit, problemTargets, progressPercent, RUN_VIEW_LABEL, availableRunViews, resolveRunView, type RunView } from '../resultRules'
import { LineChart, type ChartLine } from '../components/Chart'
import { Crumbs, ErrorText, HomeLink } from '../components/common'
import { ResultGraphs } from '../components/ResultGraphs'
import { ExportButton } from '../components/ExportButton'
import { ResultStats } from '../components/ResultStats'
import { LlmProgress } from '../components/LlmProgress'
import { LlmResult } from '../components/LlmResult'
import { LoadLive } from '../components/LoadLive'
import { LoadOverlay } from '../components/LoadOverlay'
import { LoadResult } from '../components/LoadResult'
import { Alert, Badge, ConfirmDialog, Empty, Skeleton, Tabs, Tip } from '../components/ui'
import { useAnswers } from '../components/useAnswers'
import { useNow } from '../components/useNow'
import { idleStageText } from '../idle'
import { useLiveRun, type SeriesStore } from '../components/useLiveRun'
import { dashIfEmpty, formatDuration, formatMetricValue, interruptedUntilText, metricLabel, parseLocalTime, statusLabel, targetLabel } from '../format'
import { useFetch } from '../hooks'
import { isDevice, isStreaming } from '../kinds'
import { isNotStarted, measuredTargets, missingCell, targetStateLabel } from '../runTargets'
import { joinLines, orderTargets, toLine, WINDOWS_METRICS } from '../series'
import { stopView } from '../stopState'
import { splitFailure } from '../failureText'
import type { TargetState } from '../llm'

function seconds(text: string | null): number | null {
  const moment = text ? parseLocalTime(text) : null
  return moment ? moment.getTime() / 1000 : null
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

// 대상 상태 표. 측정하지 못한 값은 0이 아니라 "-"로 쓴다.
function TargetTable({ targets }: { targets: RunTarget[] }) {
  return (
    <div className="card">
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th scope="col">대상</th>
              <th scope="col">상태</th>
              <th scope="col">오류</th>
              <th scope="col">
                측정하지 못한 항목 <Tip label="측정하지 못한 항목">값이 없는 항목은 0이 아니라 -로 보입니다.</Tip>
              </th>
            </tr>
          </thead>
          <tbody>
            {targets.map((target) => (
              <tr key={target.name}>
                <td className="long">{targetLabel(target)}</td>
                <td>
                  <Badge tone={isNotStarted(target) || target.status === 'failed' ? 'bad' : target.status === 'completed' ? 'ok' : undefined}>
                    {targetStateLabel(target)}
                  </Badge>
                </td>
                <td className="long">{target.error ? <FailureText text={target.error} /> : '-'}</td>
                <td className="long">{missingCell(target, target.missing_metrics.map(metricLabel))}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

// 숫자 칸: 큰 숫자와 이름표. 여덟 개를 넘으면 "모두 보기"로 연다.
function KpiGrid({ items }: { items: SummaryItem[] }) {
  const [showAll, setShowAll] = useState(false)
  if (items.length === 0) {
    return null
  }
  const { shown, hidden } = kpiLimit(items, showAll)
  return (
    <div className="stack">
      <dl className={shown.length > 6 ? 'kpis many' : 'kpis'}>
        {shown.map((item) => (
          <div key={item.label} className={item.bad ? 'kpi bad' : 'kpi'}>
            <dt>{item.label}</dt>
            <dd>{item.value}</dd>
            {item.sub !== undefined && <dd className="sub">{item.sub}</dd>}
          </div>
        ))}
      </dl>
      {hidden > 0 && (
        <div>
          <button type="button" onClick={() => setShowAll(true)}>
            모두 보기({items.length}개)
          </button>
        </div>
      )}
    </div>
  )
}

// 측정 중의 장비 숫자: 마지막 값이 지금 것이면 값, 아니면 "-". 최대는 지금까지의 값 가운데 가장 큰 값이다.
function liveItems(series: SeriesStore, targets: RunTarget[], now: number, intervalSec: number): SummaryItem[] {
  const items: SummaryItem[] = []
  for (const target of targets) {
    // Linux 값은 측정이 끝나야 오므로 칸을 만들지 않는다
    if (!isStreaming(target.kind) || isNotStarted(target)) {
      continue
    }
    for (const metric of ['cpu_percent', 'mem_percent']) {
      const points = series[metric]?.[target.name] ?? []
      const last = points.length > 0 ? points[points.length - 1] : null
      const fresh = isFresh(last?.t ?? null, now / 1000, intervalSec)
      const value = last !== null && fresh ? formatMetricValue(metric, last.v) : '-'
      items.push({ label: `${target.name} ${metric === 'cpu_percent' ? 'CPU' : '메모리'}`, value })
    }
  }
  return items
}

// 측정 중 장비 그래프(Windows 실시간)
function LiveCharts({ series, targets, intervalSec }: { series: SeriesStore; targets: string[]; intervalSec: number }) {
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
          <section key={metric} className="card card-pad">
            <h2>{metricLabel(metric)}</h2>
            <LineChart data={data} lines={lines} percent={metric.endsWith('_percent')} label={`${metricLabel(metric)} 그래프`} />
          </section>
        )
      })}
    </>
  )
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

// 대상 이름으로 상태를 찾는다. LLM 대상의 이름은 모델 이름이다.
function targetStates(targets: RunTarget[]): Record<string, TargetState> {
  return Object.fromEntries(targets.map((target) => [target.name, { status: target.status, error: target.error }]))
}

// 측정 화면 하나. 측정 중에도 끝난 뒤에도 같은 배치다.
function RunScreen({
  info,
  series,
  stopBusy,
  stopError,
  onStop,
  onRename,
  onDeleted,
  view,
}: {
  info: RunInfo
  series: SeriesStore
  stopBusy: boolean
  stopError: string | null
  onStop: (force: boolean) => void
  onRename: (name: string) => Promise<void>
  onDeleted: (projectId: number, folderKept: string | null) => void
  view: RunView | null
}) {
  const now = useNow()
  const [confirmForce, setConfirmForce] = useState(false)
  const finished = info.status !== 'running'
  const devices = useFetch(`devices:${info.project_id}`, (signal) => api.listDevices(info.project_id, signal))
  const stats = useFetch(`stats:${info.id}:${finished}`, (signal) =>
    finished ? api.getStats(info.id, signal) : new Promise<RunStats>(() => undefined),
  )
  const llm = info.job?.type === 'llm' ? info.job : null
  const answers = useFetch(`answers:${info.id}:${finished}`, (signal) =>
    finished && llm ? api.listAnswers(info.id, signal) : new Promise<LlmAnswer[]>(() => undefined),
  )
  const load = isLoadRun(info.job)
  const targets = orderTargets(info.targets, (devices.data ?? []).map((device) => device.name))
  const deviceTargets = measuredTargets(targets).filter((target) => isDevice(target.kind))
  // 통계 표에는 perfmanager 자체 사용량도 넣는다
  const statsTargets = measuredTargets(targets).filter((target) => target.kind !== 'llm' && target.kind !== 'load')
  const loadTarget = targets.find((target) => target.kind === 'load')
  const modelNames = (llm?.models ?? []).map((model) => model.name)
  const available = availableRunViews({ load, llm: llm !== null, devices: deviceTargets.length > 0, stats: statsTargets.length > 0 })
  const current = resolveRunView(view, available, llm !== null)
  const problems = problemTargets(info.targets.filter((target) => !isNotStarted(target))) // 시작하지 못한 장비는 따로 알린다
  const notStarted = info.targets.filter((target) => isNotStarted(target))
  const started = seconds(info.started_at)
  const idleText = finished ? null : idleStageText(info.idle_stage ?? null)  // 시작 전, 종료 전 유휴 중이면 남은 초
  const elapsed = started === null ? 0 : (finished ? (seconds(info.ended_at) ?? now / 1000) : now / 1000) - started
  const percent = progressPercent(elapsed, info.duration_sec)
  const message = stopError ?? info.last_error
  const stop = stopView({ stopping: info.stopping, lastError: info.last_error, stopBusy })
  const statsOk = stats.data !== null
  const summary: SummaryItem[] = finished
    ? [
        ...deviceSummaryItems(
          deviceTargets.map((target) => ({
            name: target.name,
            metrics: stats.data?.targets.find((item) => item.name === target.name)?.metrics ?? {},
            short_until_sec: stats.data?.targets.find((item) => item.name === target.name)?.short_until_sec ?? null,
          })),
        ),
        ...loadSummaryItems(info.job_result ?? null),
        ...llmSummaryItems(llm?.models ?? [], stats.data),
      ]
    : liveItems(series, info.targets, now, info.interval_sec)
  const loadGaps = stats.data?.targets.find((item) => item.name === loadTarget?.name)?.gaps ?? []
  const plan =
    load && statsOk
      ? overlayPlan({
          loadMetrics: availableLoadMetrics(stats.data, loadTarget?.name ?? null),
          deviceMetrics: availableDeviceMetrics(stats.data, deviceTargets.map((target) => target.name)),
          hasDevices: deviceTargets.length > 0,
        })
      : null
  const overlayShown = plan !== null && (plan.showLoad || plan.showDevices)
  const [showDeviceGraphs, setShowDeviceGraphs] = useState(false)
  const [visited, setVisited] = useState<RunView[]>([current])
  // 보던 탭은 그려 둔 채 숨긴다. 처음 보는 탭만 새로 그린다.
  if (!visited.includes(current)) {
    setVisited([...visited, current])
  }
  const runningPanels = visited.filter((item) => available.includes(item))
  const windowsNames = targets.filter((target) => isStreaming(target.kind) && target.status !== 'failed').map((target) => target.name)
  const linuxNames = targets.filter((target) => target.kind === 'linux').map((target) => target.name)

  return (
    <>
      <RunCrumbs info={info} />
      <div className="page-head">
        <div className="page-title">
          <h1>{info.name}</h1>
          <Badge tone={info.status === 'failed' ? 'bad' : info.status === 'completed' ? 'ok' : 'busy'}>{info.stopping || stopBusy ? '종료 중' : statusLabel(info.status)}</Badge>
          {notStartedNote(info.not_started_devices) !== null && <Badge tone="warn">{notStartedNote(info.not_started_devices)}</Badge>}
        </div>
        <div className="page-actions">
          {info.job?.series !== undefined && (
            <a className="button" href={routeHref({ name: 'seriesResult', id: info.project_id, first: info.job.series.first })}>
              차례 결과
            </a>
          )}
          <RenameRun info={info} onRename={onRename} />
          {finished && <DeleteRun info={info} onDeleted={onDeleted} />}
          {finished ? (
            <>
              <a className="button" href={routeHref({ name: 'project', id: info.project_id, again: info.id })}>
                다시 측정
              </a>
              <ExportButton key={info.id} runId={info.id} />
            </>
          ) : (
            stop === 'idle' && (
              <button type="button" className="danger" onClick={() => onStop(false)}>
                측정 종료
              </button>
            )
          )}
        </div>
      </div>
      <SeriesBar key={info.id} projectId={info.project_id} followRunId={info.id} finished={finished} />
      <dl className="meta">
        <div>
          <dt>시작</dt>
          <dd>{dashIfEmpty(info.started_at)}</dd>
        </div>
        <div>
          <dt>걸린 시간</dt>
          <dd>{durationOf(info, now)}</dd>
        </div>
        <div>
          <dt>간격</dt>
          <dd>{info.interval_sec}초</dd>
        </div>
        {idleText !== null && (
          <div>
            <dt>지금 단계</dt>
            <dd>{idleText}</dd>
          </div>
        )}
        {finished && (
          <div>
            <dt>종료</dt>
            <dd>{dashIfEmpty(info.ended_at)}</dd>
          </div>
        )}
        {!finished && info.duration_sec !== null && (
          <div>
            <dt>남은 시간</dt>
            <dd>{formatDuration(Math.max(0, info.duration_sec - elapsed))}</dd>
          </div>
        )}
        {!finished && info.duration_sec === null && !load && llm === null && (
          <div>
            <dt>종료</dt>
            <dd>직접 종료</dd>
          </div>
        )}
        {info.job?.simple && (
          <div>
            <dt>시험 조건</dt>
            <dd>{simpleText(info.job.simple)}</dd>
          </div>
        )}
      </dl>
      <div className="run-notes">
      {percent !== null && !finished && <progress max={100} value={percent} aria-label="측정 진행률" />}

      {stop === 'fetching' && (
        <Alert tone="info" title="결과를 가져오는 중입니다">
          <span>최대 5분까지 걸릴 수 있습니다.</span>
        </Alert>
      )}
      {stop === 'failed' && (
        <Alert
          tone="bad"
          title={message ?? '결과를 가져오지 못했습니다.'}
          actions={
            <>
              <button type="button" className="primary" onClick={() => onStop(false)} disabled={stopBusy}>
                다시 종료
              </button>
              <button type="button" className="danger" onClick={() => setConfirmForce(true)} disabled={stopBusy}>
                포기하고 끝내기
              </button>
            </>
          }
        >
          <span>가져오지 못한 Linux 값은 아직 저장되지 않았습니다.</span>
        </Alert>
      )}
      {stop === 'idle' && <ErrorText message={stopError} />}
      {info.interrupted === true && <Alert tone="info" title={`중간에 멈춤 · ${interruptedUntilText(info.interrupted_until_sec ?? 0)}`} />}
      {problems.length > 0 && info.interrupted !== true && (
        <Alert
          tone="bad"
          title={`실패한 대상 ${problems.length}개`}
        >
          <ul>
            {problems.map((item) => (
              <li key={item.name}>
                {item.name}: <FailureText text={item.reason} />
              </li>
            ))}
          </ul>
        </Alert>
      )}
      {notStarted.length > 0 && (
        <Alert tone="warn" title={`장비 ${notStarted.length}대 측정 안 됨`}>
          <ul>
            {notStarted.map((target) => (
              <li key={target.name}>
                {targetLabel(target)}: {target.error ? splitFailure(target.error).reason : targetStateLabel(target)}
              </li>
            ))}
          </ul>
        </Alert>
      )}

      {summary.length > 0 && <KpiGrid items={summary} />}
      </div>

      <Tabs<RunView>
        label="측정 보기"
        value={current}
        onChange={(next) => {
          window.location.hash = routeHref({ name: 'run', id: info.id, view: next })
        }}
        tabs={available.map((item) => ({
          id: item,
          label: RUN_VIEW_LABEL[item],
          problem: item === 'targets' && problems.length + notStarted.length > 0 ? `문제 ${problems.length + notStarted.length}` : undefined,
        }))}
      />

      {runningPanels.includes('requests') && (
        <div role="tabpanel" id="panel-requests" aria-labelledby="tab-requests" hidden={current !== 'requests'} className="tab-panel">
          {finished ? (
            <LoadResult info={info} stats={stats} />
          ) : (
            <Empty icon="info" title="측정이 끝나면 요청 결과가 나옵니다" />
          )}
        </div>
      )}
      {runningPanels.includes('answers') && (
        <div role="tabpanel" id="panel-answers" aria-labelledby="tab-answers" hidden={current !== 'answers'} className="tab-panel">
          {finished ? (
            <LlmResult
              answers={answers}
              stats={stats}
              models={modelNames}
              prompts={llm?.prompts ?? []}
              repeat={llm?.repeat ?? 1}
              ollama={(llm?.models ?? []).some((model) => model.api === 'ollama')}
              targets={targetStates(info.targets)}
            />
          ) : (
            <LiveLlm info={info} />
          )}
        </div>
      )}
      {runningPanels.includes('graphs') && (
        <div role="tabpanel" id="panel-graphs" aria-labelledby="tab-graphs" hidden={current !== 'graphs'} className="tab-panel">
          {finished ? (
            <>
              {load && plan !== null && (
                <LoadOverlay info={info} loadTarget={loadTarget} loadGaps={loadGaps} deviceTargets={deviceTargets} stats={stats} />
              )}
              {deviceTargets.length === 0 ? (
                !overlayShown && !stats.loading && <Empty icon="info" title="그릴 값이 없습니다" />
              ) : (
                <>
                  {overlayShown && (
                    <div>
                      <button type="button" aria-expanded={showDeviceGraphs} onClick={() => setShowDeviceGraphs(!showDeviceGraphs)}>
                        {showDeviceGraphs ? '장비 그래프 접기' : '장비 그래프 모두 보기'}
                      </button>
                    </div>
                  )}
                  {(!overlayShown || showDeviceGraphs) && (
                    <div className="graph-grid">
                      <ResultGraphs info={info} targets={deviceTargets} stats={stats} answers={llm ? answers.data : null} models={modelNames} />
                    </div>
                  )}
                </>
              )}
            </>
          ) : (
            <>
              {load && <LoadLive info={info} />}
              <div className="graph-grid">
                <LiveCharts series={series} targets={windowsNames} intervalSec={info.interval_sec} />
              </div>
              {linuxNames.length > 0 && <p className="muted">Linux 값은 측정이 끝나면 나옵니다.</p>}
            </>
          )}
        </div>
      )}
      {runningPanels.includes('stats') && (
        <div role="tabpanel" id="panel-stats" aria-labelledby="tab-stats" hidden={current !== 'stats'} className="tab-panel">
          {finished ? (
            <ResultStats targets={statsTargets} stats={stats} />
          ) : (
            <Empty icon="info" title="측정이 끝나면 통계가 나옵니다" />
          )}
        </div>
      )}
      {runningPanels.includes('targets') && (
        <div role="tabpanel" id="panel-targets" aria-labelledby="tab-targets" hidden={current !== 'targets'} className="tab-panel">
          <TargetTable targets={targets} />
        </div>
      )}

      {stop === 'failed' && confirmForce && (
        <ConfirmDialog
          title="결과 없이 끝내기"
          message="가져오지 못한 Linux 값은 저장되지 않습니다. 포기하고 끝낼까요?"
          confirmLabel="포기하고 끝내기"
          tone="danger"
          onConfirm={() => {
            setConfirmForce(false)
            onStop(true)
          }}
          onCancel={() => setConfirmForce(false)}
        />
      )}
    </>
  )
}

// 측정 이름 바꾸기: 진행 중에도 된다. 저장하면 화면의 이름도 바뀐다.
function RenameRun({ info, onRename }: { info: RunInfo; onRename: (name: string) => Promise<void> }) {
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState(info.name)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  if (!editing) {
    return (
      <button
        type="button"
        onClick={() => {
          setDraft(info.name)
          setError(null)
          setEditing(true)
        }}
      >
        이름 바꾸기
      </button>
    )
  }
  return (
    <form
      className="page-rename"
      onSubmit={(event) => {
        event.preventDefault()
        setBusy(true)
        setError(null)
        onRename(draft)
          .then(() => setEditing(false))
          .catch((caught) => setError(messageOf(caught)))
          .finally(() => setBusy(false))
      }}
    >
      <input aria-label="측정 이름" value={draft} onChange={(event) => setDraft(event.target.value)} autoFocus />
      <button type="submit" disabled={busy}>
        저장
      </button>
      <button type="button" onClick={() => setEditing(false)}>
        취소
      </button>
      {error !== null && <p className="field-error" role="alert">{error}</p>}
    </form>
  )
}

// 측정 지우기: 끝난 측정만. 확인 창을 거쳐야 지운다.
function DeleteRun({ info, onDeleted }: { info: RunInfo; onDeleted: (projectId: number, folderKept: string | null) => void }) {
  const [asking, setAsking] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  async function remove() {
    setBusy(true)
    setError(null)
    try {
      const result = await api.deleteRun(info.id)
      onDeleted(info.project_id, result?.folder_kept ?? null)
    } catch (caught) {
      setError(messageOf(caught))
      setAsking(false)
    } finally {
      setBusy(false)
    }
  }
  return (
    <>
      <button type="button" className="danger" onClick={() => setAsking(true)}>
        삭제
      </button>
      {asking && (
        <ConfirmDialog
          title={`'${info.name}' 삭제`}
          message="되돌릴 수 없습니다. 측정값, 답변, 측정 폴더가 모두 지워집니다."
          confirmLabel={busy ? '삭제 중…' : '삭제'}
          tone="danger"
          confirmAria={`${info.name} 삭제 확인`}
          busy={busy}
          onConfirm={() => void remove()}
          onCancel={() => setAsking(false)}
        />
      )}
      {error !== null && <p className="field-error" role="alert">{error}</p>}
    </>
  )
}

export function RunPage({ id, view }: { id: number; view: RunView | null }) {
  const live = useLiveRun(id)
  const [removed, setRemoved] = useState<{ projectId: number; folderKept: string | null } | null>(null)
  if (removed !== null) {
    return (
      <>
        <Alert tone="info" title="측정을 지웠습니다.">
          {removed.folderKept !== null && <p>측정 폴더는 남았습니다: {removed.folderKept}</p>}
        </Alert>
        <a className="button" href={routeHref({ name: 'project', id: removed.projectId, tab: 'runs' })}>
          측정 목록으로
        </a>
      </>
    )
  }
  if (!live.loaded) {
    return <Skeleton lines={5} />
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
      <RunScreen
        info={live.info}
        series={live.series}
        stopBusy={live.stopBusy}
        stopError={live.stopError}
        onStop={(force) => void live.stop(force)}
        onRename={(name) => live.rename(name)}
        onDeleted={(projectId, folderKept) => setRemoved({ projectId, folderKept })}
        view={view}
      />
      <ErrorText message={live.error} />
    </>
  )
}

// 실패 이유는 한 줄로 보이고, 도구 출력 원문은 접어 둔다. 원문은 서버에서 이미 가려져 있다.
function FailureText({ text }: { text: string }) {
  const { reason, raw } = splitFailure(text)
  if (raw === null) {
    return <>{reason}</>
  }
  return (
    <>
      <span>{reason}</span>
      <details className="failure-raw">
        <summary>도구 출력 보기</summary>
        <pre>{raw}</pre>
      </details>
    </>
  )
}
