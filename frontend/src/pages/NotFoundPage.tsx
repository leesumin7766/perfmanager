import { useEffect } from 'react'
import { HomeLink } from '../components/common'

export function NotFoundPage() {
  useEffect(() => {
    document.title = '찾을 수 없음 - perfmanager'
  }, [])
  return (
    <>
      <h1>없는 주소입니다</h1>
      <p>주소를 확인하거나 처음 화면으로 가세요.</p>
      <HomeLink />
    </>
  )
}
