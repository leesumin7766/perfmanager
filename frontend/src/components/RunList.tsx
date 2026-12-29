import { useEffect, useState } from 'react'
import { api, type RunSummary } from '../api'
import { ErrorRetry, ErrorText } from './common'
import { messageOf, isConnectionError } from '../errors'
import { formatDuration, parseLocalTime, statusLabel } from '../format'
import { notStartedNote } from '../startCheck'
import { useOnReconnect } from '../hooks'
import { routeHref } from '../route'
import { pickBase } from '../series'
import { comparableRun, compareReason } from '../load'
import { useNow } from './useNow'

function elapsed(run: RunSummary, now: number): string {
  const start = run.started_at ? parseLocalTime(run.started_at) : null
  if (!start) {
    return '-'
  }
  const end = run.ended_at ? parseLocalTime(run.ended_at) : null
  const stop = run.status === 'running' || !end ? now : end.getTime()
  return formatDuration((stop - start.getTime()) / 1000)
}

// 측정 목록: 최근 순. 끝난 측정 두 개를 고르면 비교할 수 있다. 먼저 시작한 쪽이 기준이다.
export function RunList({ projectId }: { projectId: number }) {
  const [runs, setRuns] = useState<RunSummary[] | null>(null)
  const [loaded, setLoaded] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [version, setVersion] = useState(0)
  const [selected, setSelected] = useState<number[]>([])
  const now = useNow()
  useOnReconnect(() => setVersion((value) => value + 1))

  // 비교 가능 여부와 이유는 load.ts 한 곳에서 정한다. 장비 지표가 있거나 부하 측정이어야 한다.
  function comparable(run: RunSummary): boolean {
    return comparableRun(run)
  }

  function reasonFor(run: RunSummary): string | undefined {
    return compareReason(run)
  }

  useEffect(() => {
    let cancelled = false
    api.listRuns(projectId).then(
      (list) => {
        if (!cancelled) {
          setRuns(list)
          setError(null)
          setLoaded(true)
        }
      },
      (caught: unknown) => {
        if (!cancelled) {
          setLoaded(true)
          if (!isConnectionError(caught)) {
            setError(messageOf(caught))
          }
        }
      },
    )
    return () => {
      cancelled = true
    }
  }, [projectId, version])

  if (runs === null) {
    if (!loaded) {
      return <p>불러오는 중입니다.</p>
    }
    return (
      <>
        <ErrorRetry message={error} onRetry={() => setVersion((value) => value + 1)} />
        {error === null && <p>아직 불러오지 못했습니다. 연결되면 자동으로 다시 읽습니다.</p>}
      </>
    )
  }
  if (runs.length === 0) {
    return (
      <>
        <ErrorText message={error} />
        <p>아직 측정이 없습니다.</p>
      </>
    )
  }

  function toggle(id: number) {
    setSelected((previous) => (previous.includes(id) ? previous.filter((item) => item !== id) : [...previous, id]))
  }

  // 목록을 다시 읽어 사라졌거나 진행 중이 된 측정은 고른 것에서 뺀다.
  const chosen = runs.filter((run) => selected.includes(run.id) && comparable(run))
  let compareHref: string | null = null
  if (chosen.length === 2) {
    const [base, other] = pickBase(chosen[0], chosen[1])
    compareHref = routeHref({ name: 'compare', id: projectId, base: base.id, other: other.id })
  }

  return (
    <>
      <ErrorText message={error} />
      <div className="compare-bar">
        <p className="note">끝난 측정 두 개를 고르면 비교할 수 있습니다. 먼저 시작한 측정이 기준입니다. (지금 {chosen.length}개)</p>
        <button
          type="button"
          disabled={compareHref === null}
          onClick={() => {
            if (compareHref !== null) {
              window.location.hash = compareHref
            }
          }}
        >
          비교
        </button>
      </div>
      <div className="table-wrap section-gap">
        <table>
          <thead>
            <tr>
              <th scope="col">고르기</th>
              <th scope="col">이름</th>
              <th scope="col">상태</th>
              <th scope="col">시작</th>
              <th scope="col">걸린 시간</th>
            </tr>
          </thead>
          <tbody>
            {runs.map((run) => (
              <tr key={run.id}>
                <td>
                  <input
                    type="checkbox"
                    aria-label={`${run.name} 비교에 고르기`}
                    title={reasonFor(run)}
                    disabled={!comparable(run)}
                    checked={selected.includes(run.id)}
                    onChange={() => toggle(run.id)}
                  />
                  {reasonFor(run) !== undefined && <span className="note"> {reasonFor(run)}</span>}
                </td>
                <td className="long">
                  <a href={routeHref({ name: 'run', id: run.id })}>{run.name}</a>
                  {run.job_type === 'llm' && <span className="badge"> LLM</span>}
                  {run.job_type === 'load' && <span className="badge"> 부하</span>}
                </td>
                <td>
                  <span className={`status status-${run.status}`}>{statusLabel(run.status)}</span>
                  {notStartedNote(run.not_started_devices) !== null && (
                    <span className="badge">{notStartedNote(run.not_started_devices)}</span>
                  )}
                </td>
                <td>{run.started_at ?? '-'}</td>
                <td>{elapsed(run, now)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  )
}
