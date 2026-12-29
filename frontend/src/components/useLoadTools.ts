import { useCallback, useEffect, useRef, useState } from 'react'
import { api, type LoadTools, type ToolItem } from '../api'
import { isConnectionError, messageOf } from '../errors'
import { useOnReconnect } from '../hooks'

const POLL_MS = 500

// 부하 도구가 이 PC에 있는지 읽고, 내려받는 동안에는 진행 상태를 계속 읽는다.
// onRead는 읽을 때마다, onDone은 내려받기가 끝났을 때 한 번 부른다.
export function useLoadTools(onRead: (tools: LoadTools) => void, onDone: (tools: LoadTools) => void) {
  const [tools, setTools] = useState<LoadTools | null>(null)
  const [error, setError] = useState<string | null>(null)
  const latest = useRef({ onRead, onDone })
  const wasRunning = useRef(false)
  useEffect(() => {
    latest.current = { onRead, onDone }
  })

  const accept = useCallback((next: LoadTools) => {
    setTools(next)
    setError(null)
    latest.current.onRead(next)
    const running = next.download.state === 'running'
    if (wasRunning.current && next.download.state === 'done') {
      latest.current.onDone(next)
    }
    wasRunning.current = running
  }, [])

  const run = useCallback(
    async (request: () => Promise<LoadTools>) => {
      try {
        accept(await request())
      } catch (caught) {
        if (!isConnectionError(caught)) {
          setError(messageOf(caught))
        }
      }
    },
    [accept],
  )

  const running = tools?.download.state === 'running'
  useEffect(() => {
    const controller = new AbortController()
    const read = () =>
      api.loadTools(controller.signal).then(
        (next) => {
          if (!controller.signal.aborted) {
            accept(next)
          }
        },
        (caught: unknown) => {
          if (!controller.signal.aborted && !isConnectionError(caught)) {
            setError(messageOf(caught))
          }
        },
      )
    if (!running) {
      void read()
      return () => controller.abort()
    }
    const timer = window.setInterval(() => void read(), POLL_MS)
    return () => {
      window.clearInterval(timer)
      controller.abort()
    }
  }, [running, accept])
  useOnReconnect(() => void run(() => api.loadTools()))

  return {
    tools,
    error,
    download: (items: ToolItem[]) =>
      run(async () => {
        const next = await api.downloadTools(items)
        wasRunning.current = true // 아주 빨리 끝나도 onDone을 부른다
        return next
      }),
    cancel: () => run(() => api.cancelToolDownload()),
  }
}
