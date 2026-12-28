import { useEffect, useId, useRef, useState } from 'react'
import { api } from '../api'
import { ErrorText } from './common'
import { messageOf } from '../errors'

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

// 결과 화면의 "엑셀 저장". 받는 동안 버튼을 막는다. 화면을 떠나면 요청을 취소하고 저장하지 않는다.
export function ExportButton({ runId }: { runId: number }) {
  const [mode, setMode] = useState<'one' | 'device'>('one') // 기본은 한 파일이다. 화면을 떠나면 처음으로 돌아간다.
  const [busy, setBusy] = useState(false)
  const modeId = useId()
  const [error, setError] = useState<string | null>(null)
  const current = useRef<AbortController | null>(null)

  useEffect(() => {
    return () => {
      current.current?.abort()
    }
  }, [])

  async function save() {
    current.current?.abort()
    const mine = new AbortController()
    current.current = mine
    setBusy(true)
    setError(null)
    try {
      const file = await api.exportRun(runId, mine.signal, mode === 'device' ? 'device' : undefined)
      if (!mine.signal.aborted) {
        saveFile(file.blob, file.filename)
      }
    } catch (caught) {
      if (!mine.signal.aborted) {
        setError(messageOf(caught)) // 서버 문장이나 연결 안내를 그대로 보인다. 실패한 내용은 파일로 저장하지 않는다.
      }
    } finally {
      if (current.current === mine) {
        current.current = null
        setBusy(false)
      }
    }
  }

  return (
    <div className="export">
      <fieldset className="export-mode" aria-labelledby={modeId}>
        <legend id={modeId}>저장 방식</legend>
        <label className="check">
          <input type="radio" name={modeId} checked={mode === 'one'} onChange={() => setMode('one')} /> 한 파일에 모으기
        </label>
        <label className="check">
          <input type="radio" name={modeId} checked={mode === 'device'} onChange={() => setMode('device')} /> 장비마다 파일
          나누기(zip)
        </label>
      </fieldset>
      <button type="button" className="primary" onClick={() => void save()} disabled={busy}>
        엑셀 저장
      </button>
      {busy && <p role="status">엑셀 파일을 만드는 중입니다. 긴 측정은 1분 넘게 걸릴 수 있습니다.</p>}
      <ErrorText message={error} />
    </div>
  )
}
