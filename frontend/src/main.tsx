import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'

// 화면이 떴으면 다시 불러오기 표시를 지운다(다음 실패 때 다시 한 번 불러올 수 있게)
try {
  sessionStorage.removeItem('perfmanager.reloaded')
} catch {
  // 저장소를 쓸 수 없으면 그대로 둔다
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
