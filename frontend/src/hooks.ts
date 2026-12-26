import { useCallback, useEffect, useRef, useState } from 'react'
import { subscribeConnection } from './api'
import { messageOf } from './errors'
import { parseRoute, type Route } from './route'

// 주소가 바뀔 때마다 화면을 다시 그린다. 새로 고침과 뒤로 가기는 브라우저 주소로 된다.
export function useRoute(): Route {
  const [route, setRoute] = useState<Route>(() => parseRoute(window.location.hash))
  useEffect(() => {
    const update = () => setRoute(parseRoute(window.location.hash))
    window.addEventListener('hashchange', update)
    return () => window.removeEventListener('hashchange', update)
  }, [])
  return route
}

// 서버 연결 상태. 요청이 되면 true로 돌아온다.
export function useOnline(): boolean {
  const [online, setOnline] = useState(true)
  useEffect(() => subscribeConnection(setOnline), [])
  return online
}

// 연결이 끊겼다가 다시 되면 함수를 한 번 부른다. 화면 내용은 그대로 두고 다시 읽는 데 쓴다.
export function useOnReconnect(onReconnect: () => void): void {
  const latest = useRef(onReconnect)
  useEffect(() => {
    latest.current = onReconnect
  })
  useEffect(() => {
    let online = true
    return subscribeConnection((nowOnline) => {
      if (nowOnline && !online) {
        latest.current()
      }
      online = nowOnline
    })
  }, [])
}

// 측정 상태가 바뀌면(시작, 끝) 위쪽 알림 영역이 바로 다시 읽도록 알린다.
const RUN_CHANGED = 'perfmanager:run-changed'

export function notifyRunChanged(): void {
  window.dispatchEvent(new Event(RUN_CHANGED))
}

export function onRunChanged(listener: () => void): () => void {
  window.addEventListener(RUN_CHANGED, listener)
  return () => window.removeEventListener(RUN_CHANGED, listener)
}

export type FetchState<T> = { data: T | null; error: string | null; loading: boolean; retry: () => void }

// 요청 하나를 화면에 붙인다. 화면을 떠나면 진행 중인 요청을 취소하고, 실패하면 다시 읽기를 준비한다.
// key가 바뀌면 새로 읽는다. 연결이 되살아나면 실패한 항목을 자동으로 다시 읽는다.
export function useFetch<T>(key: string, load: (signal: AbortSignal) => Promise<T>): FetchState<T> {
  const [state, setState] = useState<{ data: T | null; error: string | null; loading: boolean }>({
    data: null,
    error: null,
    loading: true,
  })
  const [attempt, setAttempt] = useState(0)
  const loadRef = useRef(load)
  useEffect(() => {
    loadRef.current = load
  })
  useEffect(() => {
    const controller = new AbortController()
    loadRef.current(controller.signal).then(
      (data) => {
        if (!controller.signal.aborted) {
          setState({ data, error: null, loading: false })
        }
      },
      (caught: unknown) => {
        if (!controller.signal.aborted) {
          setState({ data: null, error: messageOf(caught), loading: false })
        }
      },
    )
    return () => controller.abort()
  }, [key, attempt])
  const retry = useCallback(() => {
    setState((previous) => ({ ...previous, loading: true, error: null }))
    setAttempt((value) => value + 1)
  }, [])
  const failed = state.error !== null
  useOnReconnect(() => {
    if (failed) {
      retry()
    }
  })
  return { ...state, retry }
}
