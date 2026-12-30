// 차례로 재기의 진행 줄: "차례로 재는 중 · 2 / 3 · 접속자 50명"과 "모두 멈추기".
// 프로젝트의 차례가 진행 중이거나 실패로 멈춰 이유를 보여 줄 때만 보인다.
// 측정 화면은 처음 볼 때 보던 측정이 차례의 가장 최근 측정이었을 때만, 차례의 최근 측정을 따라간다.
import { useEffect, useRef, useState } from 'react'
import { api, type SeriesView } from '../api'
import { messageOf } from '../errors'
import { routeHref } from '../route'
import { followingAtOpen, followTarget, progressText } from '../seriesRun'
import { Alert } from './ui'

export function SeriesBar({ projectId, followRunId, finished }: { projectId: number; followRunId?: number; finished?: boolean }) {
  const [series, setSeries] = useState<SeriesView | null>(null)
  const [loaded, setLoaded] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [closedId, setClosedId] = useState<number | null>(null) // 닫은 실패 차례(화면에서만 감춘다)
  const lastSeen = useRef<SeriesView | null>(null) // 이 프로젝트에서 마지막으로 본 차례. 끝난 뒤에도 마지막 측정을 찾는다
  const following = useRef<boolean | null>(null) // 처음 본 때 정한다: 보고 있던 측정이 차례의 최근 측정이었나

  useEffect(() => {
    let cancelled = false
    const poll = () =>
      api
        .activeSeries()
        .then((next) => {
          if (cancelled) {
            return
          }
          const mine = next !== null && next.project_id === projectId ? next : null
          setSeries(mine)
          if (mine !== null) {
            lastSeen.current = mine
          }
          setLoaded(true)
        })
        .catch(() => undefined)
    void poll()
    const timer = window.setInterval(() => void poll(), 2000)
    return () => {
      cancelled = true
      window.clearInterval(timer)
    }
  }, [projectId])

  // 보고 있던 측정이 끝났고 차례에 그보다 나중 측정이 있으면 그 측정으로 옮긴다. 폴링이 중간 상태를 놓쳐도 최근 측정으로 간다.
  useEffect(() => {
    if (followRunId === undefined || !loaded) {
      return
    }
    const source = series ?? lastSeen.current
    if (following.current === null) {
      following.current = source !== null && followingAtOpen(followRunId, source.run_ids)
    }
    if (!following.current || source === null) {
      return
    }
    const target = followTarget(followRunId, source.run_ids, finished ?? false)
    if (target !== null) {
      window.location.hash = routeHref({ name: 'run', id: target })
    }
  }, [series, loaded, followRunId, finished])

  if (series === null) {
    return null
  }
  if (series.state.status === 'failed') {
    if (series.id === closedId) {
      return null
    }
    return (
      <div className="series-bar" role="status">
        <div className="series-text">
          <Alert tone="bad" title={`차례가 실패했습니다: ${series.state.reason ?? '이유를 알 수 없습니다.'}`} />
        </div>
        <button type="button" className="series-close" onClick={() => setClosedId(series.id)}>
          닫기
        </button>
      </div>
    )
  }
  const stop = () => {
    setError(null)
    api
      .stopSeries(series.id)
      .then(() => setSeries(null))
      .catch((caught) => setError(messageOf(caught)))
  }
  return (
    <div className="series-bar" role="status">
      <div className="series-text">
        <strong>차례로 재는 중</strong>
        <span>{progressText(series.done, series.users)}</span>
        {series.state.status === 'rest' && series.next_at !== null && <span>다음 {series.next_at.slice(11)}</span>}
      </div>
      <button type="button" className="danger series-stop" onClick={stop}>
        모두 멈추기
      </button>
      {error !== null && (
        <div className="series-text">
          <Alert tone="bad" title={error} />
        </div>
      )}
    </div>
  )
}
