import { useEffect, useState } from 'react'

// 지금 시각을 1초마다 새로 읽는다. 경과 시간 표시에 쓴다. 화면을 떠나면 멈춘다.
export function useNow(): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [])
  return now
}
