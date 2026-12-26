import { useEffect, useState } from 'react'

const MESSAGES = {
  checking: '서버 확인 중',
  connected: '서버 연결됨',
  failed: '서버에 연결할 수 없음',
}

export default function App() {
  const [status, setStatus] = useState<keyof typeof MESSAGES>('checking')

  useEffect(() => {
    fetch('/api/health')
      .then((response) => setStatus(response.ok ? 'connected' : 'failed'))
      .catch(() => setStatus('failed'))
  }, [])

  return (
    <main>
      <h1>perfmanager</h1>
      <p role="status">{MESSAGES[status]}</p>
    </main>
  )
}
