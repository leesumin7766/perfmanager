import type { LoadTools, ToolItem } from '../api'
import { downloadView, itemNames, megabytes, TOOL_DOWNLOAD_ID } from '../load'
import { Alert } from './ui'

// 부하 도구가 없을 때의 한 장짜리 안내. 내려받기와 "설치된 도구 쓰기"를 둔다. 단추를 누르기 전에는 아무것도 받지 않는다.
export function ToolDownload({
  tools,
  missing,
  error,
  onDownload,
  onCancel,
  onUseInstalled,
}: {
  tools: LoadTools
  missing: ToolItem[]
  error: string | null
  onDownload: (items: ToolItem[]) => void
  onCancel: () => void
  onUseInstalled: () => void
}) {
  const { download, items } = tools
  if (download.state === 'running') {
    const view = downloadView(tools)
    return (
      <Alert
        tone="info"
        title={view.title}
        actions={
          <button type="button" onClick={onCancel}>
            취소
          </button>
        }
      >
        <progress max={100} value={view.percent} aria-label="내려받기 진행률" />
        <span>{view.detail}</span>
        {error !== null && <span className="field-error">{error}</span>}
      </Alert>
    )
  }
  if (missing.length === 0) {
    return error === null ? null : <Alert tone="bad" title={error} />
  }
  const total = missing.reduce((sum, item) => sum + items[item].size, 0)
  const failed = download.state === 'failed'
  return (
    <Alert
      tone="info"
      title={`${itemNames(tools, missing)}가 필요합니다`}
      actions={
        <>
          <button type="button" className="primary" id={TOOL_DOWNLOAD_ID} onClick={() => onDownload(missing)}>
            {failed ? '다시 받기' : '내려받기'} ({megabytes(total)})
          </button>
          <button type="button" onClick={onUseInstalled}>
            설치된 도구 쓰기
          </button>
        </>
      }
    >
      <ul>
        {missing.map((item) => (
          <li key={item}>
            {items[item].name} {items[item].version} · {megabytes(items[item].size)} · 출처 {items[item].source} · 라이선스{' '}
            {items[item].license}
          </li>
        ))}
      </ul>
      {download.state === 'cancelled' && <span role="status">내려받기를 취소했습니다.</span>}
      {failed && download.error !== null && <span className="field-error">{download.error}</span>}
      {error !== null && <span className="field-error">{error}</span>}
    </Alert>
  )
}
