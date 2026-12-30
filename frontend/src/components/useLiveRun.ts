import { useCallback, useEffect, useRef, useState } from 'react'
import { api, ApiError, type RunInfo } from '../api'
import { isConnectionError, messageOf } from '../errors'
import { notifyRunChanged, useOnReconnect } from '../hooks'
import { isStreaming } from '../kinds'
import { type Point, WINDOWS_METRICS, afterText, mergePoints, toPoints } from '../series'

// 지표 → 장비 이름 → 점들
export type SeriesStore = Record<string, Record<string, Point[]>>

const POLL_MS = 2000

// 진행 중인 측정을 2초마다 읽는다. 요청은 앞의 것이 끝난 뒤에만 보낸다.
// 값은 이미 받은 마지막 시각 뒤만 새로 받는다. 화면을 떠나면 멈춘다.
export function useLiveRun(runId: number) {
  const [info, setInfo] = useState<RunInfo | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loaded, setLoaded] = useState(false)
  const [series, setSeries] = useState<SeriesStore>({})
  const [stopBusy, setStopBusy] = useState(false)
  const [stopError, setStopError] = useState<string | null>(null)
  const [version, setVersion] = useState(0)
  const store = useRef<SeriesStore>({})
  const knownStatus = useRef<string | null>(null)
  useOnReconnect(() => setVersion((value) => value + 1))

  // 상태가 바뀔 때만 위쪽 알림 영역에 알린다.
  const accept = useCallback((next: RunInfo) => {
    setInfo(next)
    if (knownStatus.current !== next.status) {
      knownStatus.current = next.status
      notifyRunChanged()
    }
  }, [])

  useEffect(() => {
    let cancelled = false
    let timer: number | undefined

    async function loop() {
      let keepGoing = true
      try {
        const next = await api.getRun(runId)
        if (cancelled) {
          return
        }
        accept(next)
        setError(null)
        keepGoing = next.status === 'running'
        if (keepGoing) {
          let changed = false
          for (const target of next.targets.filter((item) => isStreaming(item.kind))) {
            for (const metric of WINDOWS_METRICS) {
              const known = store.current[metric]?.[target.name] ?? []
              const after = known.length > 0 ? afterText(known[known.length - 1].t) : undefined
              const list = await api.getSamples(runId, target.name, metric, after)
              if (cancelled) {
                return
              }
              const added = toPoints(list.samples)
              if (added.length > 0) {
                const merged = mergePoints(known, added)
                store.current = {
                  ...store.current,
                  [metric]: { ...store.current[metric], [target.name]: merged },
                }
                changed = true
              }
            }
          }
          if (changed) {
            setSeries(store.current)
          }
        }
      } catch (caught) {
        if (cancelled) {
          return
        }
        if (!isConnectionError(caught)) {
          setError(messageOf(caught))
          // 측정이 없으면(404) 더 읽지 않는다.
          if (caught instanceof ApiError && caught.status === 404) {
            keepGoing = false
          }
        }
      } finally {
        if (!cancelled) {
          setLoaded(true)
        }
      }
      if (!cancelled && keepGoing) {
        timer = window.setTimeout(loop, POLL_MS)
      }
    }

    void loop()
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [runId, version, accept])

  async function rename(name: string) {
    accept(await api.renameRun(runId, name))
  }

  async function stop(force: boolean) {
    setStopBusy(true)
    setStopError(null)
    try {
      accept(await api.stopRun(runId, force))
    } catch (caught) {
      if (!isConnectionError(caught)) {
        setStopError(messageOf(caught))
      }
    } finally {
      setStopBusy(false)
    }
  }

  return { info, error, loaded, series, stop, stopBusy, stopError, rename }
}
