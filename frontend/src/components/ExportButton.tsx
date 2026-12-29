import { useEffect, useRef, useState } from 'react'
import { api } from '../api'
import { messageOf } from '../errors'
import { toast } from './toastStore'
import { Menu } from './ui'

// 파일을 받아 저장한다. 객체 주소는 저장 뒤에 해제한다.
function saveFile(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.style.display = 'none'
  document.body.appendChild(link)
  link.click()
  link.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

// 결과 화면의 "엑셀 저장" 메뉴: 한 파일로, 장비마다 나누기(zip). 받는 동안 단추를 막는다.
// 화면을 떠나면 요청을 취소하고 저장하지 않는다.
export function ExportButton({ runId }: { runId: number }) {
  const [busy, setBusy] = useState(false)
  const current = useRef<AbortController | null>(null)
  useEffect(() => {
    return () => {
      current.current?.abort()
    }
  }, [])

  async function save(mode: 'one' | 'device') {
    current.current?.abort()
    const mine = new AbortController()
    current.current = mine
    setBusy(true)
    try {
      const file = await api.exportRun(runId, mine.signal, mode === 'device' ? 'device' : undefined)
      if (!mine.signal.aborted) {
        saveFile(file.blob, file.filename)
      }
    } catch (caught) {
      if (!mine.signal.aborted) {
        toast(messageOf(caught), 'bad') // 서버 문장이나 연결 안내를 그대로 보인다. 실패한 내용은 파일로 저장하지 않는다.
      }
    } finally {
      if (current.current === mine) {
        current.current = null
        setBusy(false)
      }
    }
  }

  return (
    <>
      <Menu
        label="엑셀 저장"
        text={busy ? '만드는 중…' : '엑셀 저장'}
        primary
        disabled={busy}
        trigger={null}
        items={[
          { label: '한 파일로', onSelect: () => void save('one') },
          { label: '장비마다 나누기 (zip)', onSelect: () => void save('device') },
        ]}
      />
    </>
  )
}
