import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true, // Host를 대상 주소로 바꾼다
        configure(proxy) {
          // 개발 화면 자신의 주소에서 온 요청만 Origin을 대상 주소로 바꾼다. 다른 Origin은 그대로 두어 서버가 막게 한다.
          const devPages = ['http://localhost:5173', 'http://127.0.0.1:5173']
          proxy.on('proxyReq', (proxyReq, req) => {
            if (req.headers.origin && devPages.includes(req.headers.origin)) {
              proxyReq.setHeader('origin', 'http://127.0.0.1:8000')
            }
          })
        },
      },
    },
  },
})
