import { useEffect, useRef, useState } from 'react'
import { api } from '../api'
import { isConnectionError, messageOf } from '../errors'
import { LIVE_LOAD_METRICS } from '../load'
import { afterText, mergePoints, toPoints, type Point } from '../series'

const POLL_MS = 3000 // 값은 약 3초 늦게 나온다. 3초마다 새 값을 받는다.

// 진행 중인 부하 측정의 지표를 3초마다 읽는다. 요청은 앞의 것이 끝난 뒤에만 보낸다. 값은 받은 뒤만 새로 받는다.
export function useLoadSeries(runId: number, target: string, enabled: boolean) {
  const [series, setSeries] = useState<Record<string, Point[]>>({})
  const [error, setError] = useState<string | null>(null)
  const store = useRef<Record<string, Point[]>>({})

  useEffect(() => {
    if (!enabled) {
      return
    }
    let cancelled = false
    let timer: number | undefined
    async function loop() {
      try {
        let changed = false
        for (const { metric } of LIVE_LOAD_METRICS) {
          const known = store.current[metric] ?? []
          const after = known.length > 0 ? afterText(known[known.length - 1].t) : undefined
          const list = await api.getSamples(runId, target, metric, after)
          if (cancelled) {
            return
          }
          const added = toPoints(list.samples)
          if (added.length > 0) {
            store.current = { ...store.current, [metric]: mergePoints(known, added) }
            changed = true
          }
        }
        if (changed) {
          setSeries(store.current)
        }
        setError(null)
      } catch (caught) {
        if (!cancelled && !isConnectionError(caught)) {
          setError(messageOf(caught))
        }
      }
      if (!cancelled) {
        timer = window.setTimeout(() => void loop(), POLL_MS)
      }
    }
    void loop()
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [runId, target, enabled])

  return { series, error }
}
