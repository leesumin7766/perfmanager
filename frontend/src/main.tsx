import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'

// 화면 파일을 끝내 받지 못했으면(index.html의 안내) 화면을 그리지 않는다. 다시 불러오기 표시는 index.html이 load 뒤에 지운다.
if (!(window as { __perfmanagerBroken?: boolean }).__perfmanagerBroken) {
  createRoot(document.getElementById('root')!).render(
    <StrictMode>
      <App />
    </StrictMode>,
  )
  ;(window as { __perfmanagerMounted?: boolean }).__perfmanagerMounted = true
}
