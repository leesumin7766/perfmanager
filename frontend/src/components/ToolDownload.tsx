import type { LoadTools, ToolItem } from '../api'
import { downloadView, itemNames, megabytes, TOOL_DOWNLOAD_ID } from '../load'
import { ErrorText } from './common'

// 부하 도구가 없을 때 보이는 안내와 내려받기. 단추를 누르기 전에는 아무것도 받지 않는다.
export function ToolDownload({
  tools,
  missing,
  error,
  onDownload,
  onCancel,
}: {
  tools: LoadTools
  missing: ToolItem[]
  error: string | null
  onDownload: (items: ToolItem[]) => void
  onCancel: () => void
}) {
  const { download, items } = tools
  if (download.state === 'running') {
    const view = downloadView(tools)
    return (
      <div className="tool-download section-gap">
        <p role="status">{view.title}</p>
        <progress max={100} value={view.percent} aria-label="내려받기 진행률" />
        <p className="note">{view.detail}</p>
        <button type="button" onClick={onCancel}>
          취소
        </button>
        <ErrorText message={error} />
      </div>
    )
  }
  if (missing.length === 0) {
    return <ErrorText message={error} />
  }
  const total = missing.reduce((sum, item) => sum + items[item].size, 0)
  const failed = download.state === 'failed'
  return (
    <div className="tool-download section-gap">
      <p>
        <strong>이 PC에 {itemNames(tools, missing)}가 없습니다.</strong> 내려받으면 바로 쓸 수 있습니다.
      </p>
      <ul>
        {missing.map((item) => (
          <li key={item}>
            {items[item].name} {items[item].version} · {megabytes(items[item].size)} · 출처 {items[item].source} · 라이선스{' '}
            {items[item].license}
          </li>
        ))}
      </ul>
      <button type="button" className="primary" id={TOOL_DOWNLOAD_ID} onClick={() => onDownload(missing)}>
        {failed ? '다시 받기' : '내려받기'} ({megabytes(total)})
      </button>
      {download.state === 'cancelled' && <p role="status">내려받기를 취소했습니다.</p>}
      <ErrorText message={failed ? download.error : null} />
      <ErrorText message={error} />
      <p className="note">
        공식 배포처에서 받아 perfmanager의 데이터 폴더에만 둡니다. 관리자 권한이 필요 없고 PC 설정을 바꾸지 않습니다. 이미 설치한 도구가
        있으면 아래에 경로를 적으세요.
      </p>
    </div>
  )
}
