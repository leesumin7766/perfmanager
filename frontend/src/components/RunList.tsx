import { useEffect, useId, useState } from 'react'
import { api, type RunSummary } from '../api'
import { ErrorRetry, ErrorText } from './common'
import { messageOf, isConnectionError } from '../errors'
import { formatDuration, parseLocalTime, statusLabel } from '../format'
import { notStartedNote } from '../startCheck'
import { useOnReconnect } from '../hooks'
import { routeHref } from '../route'
import { pickBase } from '../series'
import { comparableRun, compareReason } from '../load'
import { filterRuns, nextRunSort, pruneSelection, sortRuns, type RunKind, type RunSort, type SortKey } from '../runListRules'
import { Badge, ConfirmDialog, Empty, Icon, Menu, Skeleton } from './ui'
import { SeriesBar } from './SeriesBar'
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

// 줄 아래에 붙는 종류 글자. 작업이 없으면 장비만이다.
function kindText(run: RunSummary): string {
  if (run.job_type === 'llm') {
    return 'LLM 응답 비교'
  }
  if (run.job_type === 'load') {
    return '부하 테스트'
  }
  return '장비만'
}

const KIND_OPTIONS: { value: RunKind; label: string }[] = [
  { value: 'all', label: '모든 종류' },
  { value: 'devices', label: '장비만' },
  { value: 'load', label: '부하 테스트' },
  { value: 'llm', label: 'LLM 응답 비교' },
]

// 상태의 색. 뜻은 글자가 맡는다.
const STATUS_TONE: Record<string, 'ok' | 'bad' | 'busy'> = { completed: 'ok', failed: 'bad', running: 'busy' }

const SORTABLE: { key: SortKey; label: string }[] = [
  { key: 'name', label: '이름' },
  { key: 'started', label: '시작' },
  { key: 'duration', label: '걸린 시간' },
]

// 측정 목록: 찾기, 종류 거르기, 머리글 정렬, 고른 줄의 비교. 비교는 끝난 측정 두 개만 된다. 먼저 시작한 쪽이 기준이다.
export function RunList({ projectId, onNew }: { projectId: number; onNew: () => void }) {
  const [runs, setRuns] = useState<RunSummary[] | null>(null)
  const [loaded, setLoaded] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [version, setVersion] = useState(0)
  const [selected, setSelected] = useState<number[]>([])
  const [query, setQuery] = useState('')
  const [kind, setKind] = useState<RunKind>('all')
  const [sort, setSort] = useState<RunSort>(null)
  const [deleting, setDeleting] = useState<RunSummary | null>(null) // 지우기를 확인하는 측정
  const [deleteBusy, setDeleteBusy] = useState(false)
  const [notice, setNotice] = useState<string | null>(null) // 지운 뒤의 안내(폴더가 남았을 때의 이유)
  const searchId = useId()
  const kindId = useId()
  const now = useNow()
  useOnReconnect(() => setVersion((value) => value + 1))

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
      return <Skeleton />
    }
    return <ErrorRetry message={error} onRetry={() => setVersion((value) => value + 1)} />
  }
  if (runs.length === 0) {
    return (
      <>
        <ErrorText message={error} />
        <Empty icon="info" title="측정이 없습니다" action={{ label: '새 측정', primary: true, onClick: onNew }} />
      </>
    )
  }

  const visible = sortRuns(filterRuns(runs, query, kind), sort)
  const visibleIds = visible.map((run) => run.id)
  // 거르기로 숨은 줄은 고른 것에서 뺀다(화면을 그리면서 맞춘다)
  const picked = pruneSelection(selected, visibleIds)
  if (picked.length !== selected.length) {
    setSelected(picked)
  }

  function comparable(run: RunSummary): boolean {
    return comparableRun(run)
  }

  const chosen = runs.filter((run) => picked.includes(run.id) && comparable(run))
  let compareHref: string | null = null
  if (chosen.length === 2) {
    const [base, other] = pickBase(chosen[0], chosen[1])
    compareHref = routeHref({ name: 'compare', id: projectId, base: base.id, other: other.id })
  }

  function toggle(id: number) {
    setSelected((previous) => (previous.includes(id) ? previous.filter((item) => item !== id) : [...previous, id]))
  }

  return (
    <div className="stack">
      <ErrorText message={error} />
      <div className="toolbar">
        <div className="search">
          <Icon name="search" />
          <label className="sr-only" htmlFor={searchId}>
            측정 찾기
          </label>
          <input id={searchId} type="search" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="이름으로 찾기" />
        </div>
        <label className="sr-only" htmlFor={kindId}>
          종류
        </label>
        <select id={kindId} value={kind} onChange={(event) => setKind(event.target.value as RunKind)}>
          {KIND_OPTIONS.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
        <div className="spacer" />
        <button type="button" className="primary" onClick={onNew}>
          <Icon name="plus" />
          새 측정
        </button>
      </div>

      {visible.length === 0 ? (
        <Empty
          icon="search"
          title="맞는 측정이 없습니다"
          action={{
            label: '거르기 지우기',
            onClick: () => {
              setQuery('')
              setKind('all')
            },
          }}
        />
      ) : (
        <div className="card">
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th scope="col" className="tight">
                    <span className="sr-only">비교에 고르기</span>
                  </th>
                  {SORTABLE.map((column) => (
                    <th
                      key={column.key}
                      scope="col"
                      aria-sort={sort?.key === column.key ? (sort.dir === 'asc' ? 'ascending' : 'descending') : 'none'}
                      className={column.key === 'duration' ? 'num' : undefined}
                    >
                      <button type="button" className="sort-button" onClick={() => setSort(nextRunSort(sort, column.key))}>
                        {column.label}
                        <span className="mark" aria-hidden="true">
                          {sort?.key === column.key ? (sort.dir === 'asc' ? '▲' : '▼') : '↕'}
                        </span>
                      </button>
                    </th>
                  ))}
                  <th scope="col">상태</th>
                  <th scope="col" className="tight"><span className="sr-only">메뉴</span></th>
                </tr>
              </thead>
              <tbody>
                {visible.map((run) => {
                  const selectedHere = picked.includes(run.id)
                  const full = !selectedHere && picked.length >= 2
                  const reason = compareReason(run) ?? (full ? '두 개까지 고를 수 있습니다.' : undefined)
                  const pickable = comparable(run) && !full
                  return (
                    <tr key={run.id} className={selectedHere ? 'selected' : undefined}>
                      <td className="tight">
                        <input
                          type="checkbox"
                          aria-label={`${run.name}${runs.filter((item) => item.name === run.name).length > 1 ? `(${run.started_at ?? run.id})` : ''} 비교에 고르기`}
                          title={reason}
                          aria-description={reason}
                          disabled={!pickable}
                          checked={selectedHere}
                          onChange={() => toggle(run.id)}
                        />
                      </td>
                      <td className="long">
                        <a className="cell-main" href={routeHref({ name: 'run', id: run.id })}>
                          {run.name}
                        </a>
                        <span className="cell-sub">{kindText(run)}</span>
                      </td>
                      <td className="nowrap">{run.started_at ?? '-'}</td>
                      <td className="num nowrap">{elapsed(run, now)}</td>
                      <td>
                        <span className="state">
                          <Badge tone={STATUS_TONE[run.status]}>{statusLabel(run.status)}</Badge>
                          {notStartedNote(run.not_started_devices) !== null && (
                            <Badge tone="warn">{notStartedNote(run.not_started_devices)}</Badge>
                          )}
                        </span>
                      </td>
                      <td className="tight">
                        <Menu
                          label={`${run.name} 메뉴`}
                          trigger={<Icon name="more" />}
                          items={[
                            ...(run.series_first != null
                              ? [{ label: '차례 결과', onSelect: () => (window.location.hash = routeHref({ name: 'seriesResult', id: run.project_id, first: run.series_first ?? 0 })) }]
                              : []),
                            {
                              label: '삭제',
                              danger: true,
                              disabled: run.status === 'running',
                              onSelect: () => setDeleting(run),
                            },
                          ]}
                        />
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}

      <SeriesBar projectId={projectId} />
      {notice !== null && (
        <p role="status" className="field-ok">
          {notice}
        </p>
      )}
      {deleting !== null && (
        <ConfirmDialog
          title={`'${deleting.name}' 삭제`}
          message="되돌릴 수 없습니다. 측정값, 답변, 측정 폴더가 모두 지워집니다."
          confirmLabel={deleteBusy ? '삭제 중…' : '삭제'}
          tone="danger"
          confirmAria={`${deleting.name} 삭제 확인`}
          busy={deleteBusy}
          onConfirm={() => {
            const target = deleting
            setDeleteBusy(true)
            api
              .deleteRun(target.id)
              .then((result) => {
                setDeleting(null)
                setNotice(result?.folder_kept ? `측정은 지웠습니다. 측정 폴더는 남았습니다: ${result.folder_kept}` : null)
                setSelected((current) => current.filter((id) => id !== target.id))
                setVersion((value) => value + 1)
              })
              .catch((caught: unknown) => {
                setDeleting(null)
                setError(messageOf(caught))
              })
              .finally(() => setDeleteBusy(false))
          }}
          onCancel={() => setDeleting(null)}
        />
      )}
      {picked.length > 0 && (
        <div className="selection-bar" role="region" aria-label="고른 측정">
          <span>{picked.length} / 2 선택</span>
          <button
            type="button"
            className="primary"
            disabled={compareHref === null}
            onClick={() => {
              if (compareHref !== null) {
                window.location.hash = compareHref
              }
            }}
          >
            비교
          </button>
          <button type="button" className="ghost" onClick={() => setSelected([])}>
            선택 해제
          </button>
        </div>
      )}
    </div>
  )
}
