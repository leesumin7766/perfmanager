// 시나리오 파일 찾아보기(사이클 26): 폴더를 눌러 들어가고 파일을 누르면 그 경로를 고른다.
// 파일 내용은 읽지 않는다. 이름만 보인다.
import { useEffect, useState } from 'react'
import { api, type LoadFilesView } from '../api'
import { messageOf } from '../errors'
import { Dialog } from './ui'

export function ScenarioBrowser({
  tool,
  start,
  onPick,
  onClose,
}: {
  tool: 'k6' | 'jmeter'
  start: string // 처음 보일 폴더(비면 드라이브와 문서 폴더)
  onPick: (path: string) => void
  onClose: () => void
}) {
  const [folder, setFolder] = useState(start)
  const [view, setView] = useState<LoadFilesView | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    api.loadFiles(tool, folder).then(
      (next) => {
        if (!cancelled) {
          setView(next)
          setError(null)
        }
      },
      (caught: unknown) => {
        if (!cancelled) {
          setError(messageOf(caught))
        }
      },
    )
    return () => {
      cancelled = true
    }
  }, [tool, folder])

  return (
    <Dialog title="시나리오 파일 찾아보기" onClose={onClose}>
      <div className="stack">
        <div className="row">
          <button type="button" disabled={view?.parent == null} onClick={() => view?.parent != null && setFolder(view.parent)}>
            위 폴더
          </button>
          <span className="browse-path">{view?.folder ?? (folder === '' ? '드라이브와 문서 폴더' : folder)}</span>
        </div>
        {error !== null && <p className="field-error" role="alert">{error}</p>}
        {view !== null && view.roots !== null && (
          <ul className="link-rows">
            {view.roots.map((root) => (
              <li key={root}>
                <button type="button" className="browse-row" onClick={() => setFolder(root)}>
                  {root}
                </button>
              </li>
            ))}
          </ul>
        )}
        {view !== null && view.roots === null && (
          <ul className="link-rows">
            {view.folders.map((name) => (
              <li key={`folder-${name}`}>
                <button type="button" className="browse-row" onClick={() => setFolder(joinPath(view.folder, name))}>
                  {name}
                </button>
              </li>
            ))}
            {view.files.map((name) => (
              <li key={`file-${name}`}>
                <button type="button" className="browse-row" onClick={() => onPick(joinPath(view.folder, name))}>
                  {name}
                </button>
              </li>
            ))}
            {view.files.length === 0 && view.folders.length === 0 && <li className="browse-note">이 폴더에는 시나리오 파일이 없습니다.</li>}
          </ul>
        )}
        {view !== null && view.truncated && <p className="browse-note">항목이 많아 500개까지만 보입니다. 폴더를 더 들어가 보세요.</p>}
      </div>
    </Dialog>
  )
}

// 폴더와 이름을 이어 붙인다. 드라이브 루트(C:\)에는 구분자를 또 넣지 않는다.
function joinPath(folder: string, name: string): string {
  return folder.endsWith('\\') || folder.endsWith('/') ? `${folder}${name}` : `${folder}\\${name}`
}
