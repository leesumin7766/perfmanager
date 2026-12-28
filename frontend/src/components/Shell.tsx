import { useEffect, useRef, useState, type ReactNode } from 'react'
import { api, type RunInfo } from '../api'
import { formatDuration, parseLocalTime } from '../format'
import { onRunChanged, useOnline, useRoute } from '../hooks'
import { screenOf } from '../help/screens'
import { HelpDrawer } from './HelpDrawer'
import { routeHref } from '../route'

// 진행 중인 측정을 3초마다 찾는다. 연결이 되살아나면 이 확인도 다시 성공해 안내가 사라진다.
function useActiveRun(): RunInfo | null {
  const [active, setActive] = useState<RunInfo | null>(null)
  useEffect(() => {
    let cancelled = false
    const look = () => {
      api
        .activeRun()
        .then((run) => {
          if (!cancelled) {
            setActive(run)
          }
        })
        .catch(() => undefined) // 연결 안내는 Shell의 연결 상태가 맡는다
    }
    look()
    const timer = window.setInterval(look, 3000)
    const unlisten = onRunChanged(look) // 측정이 시작되거나 끝나면 기다리지 않고 바로 다시 읽는다
    return () => {
      cancelled = true
      window.clearInterval(timer)
      unlisten()
    }
  }, [])
  return active
}

function Elapsed({ since }: { since: string | null }) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [])
  const started = since ? parseLocalTime(since) : null
  if (!started) {
    return <span>-</span>
  }
  return <span>{formatDuration((now - started.getTime()) / 1000)}</span>
}

export function Shell({ children }: { children: ReactNode }) {
  const online = useOnline()
  const active = useActiveRun()
  const route = useRoute()
  const [helpOpen, setHelpOpen] = useState(false)
  const helpButton = useRef<HTMLButtonElement>(null)

  // 닫으면 초점을 도움말 단추로 돌려보낸다.
  function closeHelp() {
    setHelpOpen(false)
    helpButton.current?.focus()
  }

  return (
    <>
      <header className="topbar">
        <a href="#/" className="brand">
          perfmanager
        </a>
        {active && (
          <p className="active-run">
            진행 중인 측정: <a href={routeHref({ name: 'run', id: active.id })}>{active.name}</a> ·{' '}
            {active.stopping ? '종료 중' : <>경과 <Elapsed since={active.started_at} /></>}
          </p>
        )}
        <a href={routeHref({ name: 'ai' })} className="ai-link">
          AI로 설정
        </a>
        <button
          type="button"
          ref={helpButton}
          className="help-button"
          aria-expanded={helpOpen}
          onClick={() => setHelpOpen((open) => !open)}
        >
          도움말
        </button>
      </header>
      {!online && (
        <p role="alert" className="banner">
          서버에 연결할 수 없습니다. perfmanager가 켜져 있는지 확인하세요.
        </p>
      )}
      <main className="page">{children}</main>
      {helpOpen && (
        <HelpDrawer
          screen={screenOf(route.name, route.name === 'project' ? route.tab : undefined)}
          onClose={closeHelp}
        />
      )}
    </>
  )
}
