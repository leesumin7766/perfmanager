import { useEffect, useState } from 'react'
import { api, type LlmAnswer } from '../api'
import { isConnectionError, messageOf } from '../errors'
import { useOnReconnect } from '../hooks'

const POLL_MS = 3000

// 진행 중인 측정의 답변을 3초마다 읽는다. 앞의 요청이 끝나야 다음 요청을 보낸다. 화면을 떠나면 멈춘다.
// live가 아니면 한 번만 읽는다.
export function useAnswers(runId: number, live: boolean): { answers: LlmAnswer[] | null; error: string | null } {
  const [answers, setAnswers] = useState<LlmAnswer[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [version, setVersion] = useState(0)
  useOnReconnect(() => setVersion((value) => value + 1))

  useEffect(() => {
    let cancelled = false
    let timer: number | undefined

    async function loop() {
      try {
        const list = await api.listAnswers(runId)
        if (cancelled) {
          return
        }
        setAnswers(list)
        setError(null)
      } catch (caught) {
        if (!cancelled && !isConnectionError(caught)) {
          setError(messageOf(caught))
        }
      }
      if (!cancelled && live) {
        timer = window.setTimeout(loop, POLL_MS)
      }
    }

    void loop()
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [runId, live, version])

  return { answers, error }
}
