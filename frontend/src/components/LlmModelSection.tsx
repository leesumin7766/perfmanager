import { useId, useState, type FormEvent } from 'react'
import { api, ApiError, type LlmApi, type LlmModel } from '../api'
import { isConnectionError, messageOf } from '../errors'
import { addressPlaceholder, apiLabel, checkMessage } from '../llm'
import { ErrorText, Section } from './common'

// LLM 모델 영역. 장비 영역과 같은 방식이다: 등록, 목록, 연결 확인, 삭제.
// API 키는 연결 확인 요청에만 쓰고, 요청이 끝나면 비운다. 저장하지 않는다.
export function LlmModelSection({
  projectId,
  models,
  onChanged,
  active = true,
}: {
  projectId: number
  models: LlmModel[]
  onChanged: () => void
  active?: boolean // 이 탭이 보이는 중인지. 숨기면 입력한 키를 지운다.
}) {
  // 등록 양식: 등록한 모델이 없으면 처음부터 열려 있다. 버튼으로 열고 닫는다.
  const [formOpen, setFormOpen] = useState<boolean | null>(null)
  const open = formOpen ?? models.length === 0
  return (
    <Section title="LLM 모델">
      <p className="note">키는 저장하지 않습니다. 연결 확인과 측정 시작 때마다 입력하세요.</p>
      <div className="form-row">
        <button type="button" aria-expanded={open} onClick={() => setFormOpen(!open)}>
          {open ? '등록 닫기' : 'LLM 모델 등록'}
        </button>
      </div>
      <LlmModelForm projectId={projectId} onCreated={onChanged} hidden={!open} />
      {models.length === 0 && <p>등록된 LLM 모델이 없습니다.</p>}
      {models.length > 0 && (
        <div className="table-wrap section-gap">
          <table>
            <thead>
              <tr>
                <th scope="col">이름</th>
                <th scope="col">종류</th>
                <th scope="col">주소</th>
                <th scope="col">모델 이름</th>
                <th scope="col">작업</th>
              </tr>
            </thead>
            <tbody>
              {models.map((model) => (
                <LlmModelRow key={model.id} model={model} onChanged={onChanged} active={active} />
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Section>
  )
}

function LlmModelForm({ projectId, onCreated, hidden }: { projectId: number; onCreated: () => void; hidden: boolean }) {
  const [name, setName] = useState('')
  const [apiKind, setApiKind] = useState<LlmApi>('ollama')
  const [baseUrl, setBaseUrl] = useState('')
  const [model, setModel] = useState('')
  const [needsKey, setNeedsKey] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const ids = { name: useId(), api: useId(), url: useId(), model: useId(), key: useId() }

  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await api.createLlmModel(projectId, {
        name: name.trim(),
        api: apiKind,
        base_url: baseUrl.trim(),
        model: model.trim(),
        needs_key: needsKey,
      })
      setName('')
      setModel('')
      onCreated()
    } catch (caught) {
      if (!isConnectionError(caught)) {
        setError(messageOf(caught))
      }
    } finally {
      setBusy(false)
    }
  }

  return (
    <form onSubmit={submit} className="form-grid section-gap" hidden={hidden}>
      <ErrorText message={error} />
      <label htmlFor={ids.name}>이름</label>
      <input id={ids.name} value={name} onChange={(event) => setName(event.target.value)} required />

      <label htmlFor={ids.api}>종류</label>
      <select
        id={ids.api}
        value={apiKind}
        onChange={(event) => setApiKind(event.target.value as LlmApi)}
      >
        <option value="ollama">{apiLabel('ollama')}</option>
        <option value="openai">{apiLabel('openai')}</option>
      </select>

      <label htmlFor={ids.url}>주소</label>
      <input
        id={ids.url}
        value={baseUrl}
        placeholder={addressPlaceholder(apiKind)}
        onChange={(event) => setBaseUrl(event.target.value)}
        required
      />

      <label htmlFor={ids.model}>모델 이름</label>
      <input id={ids.model} value={model} onChange={(event) => setModel(event.target.value)} required />

      <label htmlFor={ids.key} className="check">
        <input id={ids.key} type="checkbox" checked={needsKey} onChange={(event) => setNeedsKey(event.target.checked)} />{' '}
        API 키가 필요함
      </label>

      <div>
        <button type="submit" className="primary" disabled={busy}>
          모델 등록
        </button>
      </div>
    </form>
  )
}

function LlmModelRow({ model, onChanged, active }: { model: LlmModel; onChanged: () => void; active: boolean }) {
  const [key, setKey] = useState('')
  // 탭을 옮기면 입력한 키를 지운다. 키는 저장하지 않는다. 보이는 상태가 바뀔 때 그리면서 맞춘다.
  const [wasActive, setWasActive] = useState(active)
  if (active !== wasActive) {
    setWasActive(active)
    if (!active) {
      setKey('')
    }
  }
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const keyId = useId()

  async function check() {
    setBusy(true)
    setError(null)
    setResult(null)
    try {
      const response = await api.checkLlmModel(model.id, model.needs_key && key !== '' ? key : undefined)
      setResult(checkMessage(response, null))
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 502) {
        setResult(checkMessage(null, caught.message))
      } else if (!isConnectionError(caught)) {
        setError(messageOf(caught))
      }
    } finally {
      setKey('') // 키는 요청이 끝나면 비운다
      setBusy(false)
    }
  }

  async function remove() {
    setBusy(true)
    setError(null)
    try {
      await api.deleteLlmModel(model.id)
      onChanged()
    } catch (caught) {
      if (!isConnectionError(caught)) {
        setError(messageOf(caught))
      }
    } finally {
      setBusy(false)
      setConfirmDelete(false)
    }
  }

  return (
    <tr>
      <td>{model.name}</td>
      <td>{apiLabel(model.api)}</td>
      <td>
        {model.base_url}
        {model.external && <span className="badge"> 외부 서버</span>}
      </td>
      <td>{model.model}</td>
      <td>
        {model.needs_key && (
          <span className="inline-form">
            <label htmlFor={keyId}>API 키</label>
            <input
              id={keyId}
              type="password"
              autoComplete="new-password"
              value={key}
              onChange={(event) => setKey(event.target.value)}
            />
          </span>
        )}{' '}
        <button type="button" onClick={() => void check()} disabled={busy} aria-label={`${model.name} 연결 확인`}>
          연결 확인
        </button>{' '}
        {confirmDelete ? (
          <span className="confirm">
            <span>삭제할까요?</span>{' '}
            <button type="button" className="danger" onClick={() => void remove()} disabled={busy} aria-label={`${model.name} 삭제 확인`}>
              삭제 확인
            </button>{' '}
            <button type="button" onClick={() => setConfirmDelete(false)} aria-label={`${model.name} 삭제 취소`}>
              취소
            </button>
          </span>
        ) : (
          <button type="button" className="danger" onClick={() => setConfirmDelete(true)} disabled={busy} aria-label={`${model.name} 삭제`}>
            삭제
          </button>
        )}
        {result !== null && <p role="status">{result}</p>}
        <ErrorText message={error} />
      </td>
    </tr>
  )
}
