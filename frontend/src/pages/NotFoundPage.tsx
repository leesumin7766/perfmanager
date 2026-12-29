import { useEffect } from 'react'
import { Alert } from '../components/ui'
import { routeHref } from '../route'

export function NotFoundPage() {
  useEffect(() => {
    document.title = '찾을 수 없음 - perfmanager'
  }, [])
  return (
    <Alert
      tone="warn"
      title="없는 주소입니다"
      actions={
        <a className="button" href={routeHref({ name: 'home' })}>
          처음으로
        </a>
      }
    />
  )
}
