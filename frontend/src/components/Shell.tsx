import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { api, type RunInfo } from '../api'
import { formatDuration, parseLocalTime } from '../format'
import { onRunChanged, useOnline, useOnReconnect, useRoute } from '../hooks'
import { screenOf } from '../help/screens'
import { HelpDrawer } from './HelpDrawer'
import { Icon, Toasts } from './ui'
import { HelpContext } from './helpContext'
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

// 서버의 버전. 읽지 못하면 null이고 아무것도 보이지 않는다. 다시 연결되면 새 버전일 수 있어 다시 읽는다.
function useVersion(): string | null {
  const [version, setVersion] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)
  useOnReconnect(() => setAttempt((value) => value + 1))
  useEffect(() => {
    let cancelled = false
    api.version().then(
      (body) => {
        if (!cancelled) {
          setVersion(body.version)
        }
      },
      () => undefined,
    )
    return () => {
      cancelled = true
    }
  }, [attempt])
  return version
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
  const version = useVersion()
  const route = useRoute()
  // 도움말 칸의 상태. 주제를 바꿔 여는 것은 seq를 올려 칸을 새로 그린다.
  const [help, setHelp] = useState<{ open: boolean; topic?: string; seq: number }>({ open: false, seq: 0 })
  const openHelp = useCallback((topic?: string) => {
    setHelp((current) => ({ open: true, topic, seq: current.seq + 1 }))
  }, [])

  // 초점은 도움말 칸이 열었던 단추로 돌려보낸다.
  const closeHelp = useCallback(() => {
    setHelp((current) => ({ ...current, open: false }))
  }, [])

  return (
    <HelpContext.Provider value={openHelp}>
      <header className="topbar">
        <a href="#/" className="brand">
          <Icon name="logo" />
          perfmanager
        </a>
        {version && <span className="version">v{version}</span>}
        <span className="spacer" />
        {active && (
          <a
            className="run-chip"
            href={routeHref({ name: 'run', id: active.id })}
            title={`진행 중인 측정: ${active.name}`}
          >
            <span className="dot busy live" aria-hidden="true" />
            <span className="name">{active.name}</span>
            <span className="time">{active.stopping ? '종료 중' : <Elapsed since={active.started_at} />}</span>
          </a>
        )}
        <button
          type="button"
          aria-expanded={help.open}
          aria-controls="help-drawer"
          onClick={() => (help.open ? closeHelp() : openHelp())}
        >
          <Icon name="help" />
          도움말
        </button>
      </header>
      {!online && (
        <p role="alert" className="banner">
          서버에 연결할 수 없습니다. perfmanager가 켜져 있는지 확인하세요.
        </p>
      )}
      <main className="page">{children}</main>
      {help.open && (
        <HelpDrawer
          key={help.seq}
          screen={screenOf(route.name, route.name === 'project' ? route.tab : undefined)}
          startTopic={help.topic}
          onClose={closeHelp}
        />
      )}
      <Toasts />
    </HelpContext.Provider>
  )
}
