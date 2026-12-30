// LLM 모델 목록(28단계 파트 C). 표, 모델 등록(옆 칸), 연결 확인(키가 필요하면 키 칸 하나짜리 대화 상자), 삭제(확인).
// API 키는 연결 확인 요청에만 쓰고 화면 메모리에만 둔다. 요청이 끝나면 비운다. 저장하지 않는다.
import { useId, useState, type FormEvent } from 'react'
import { api, ApiError, type LlmApi, type LlmCheckResult, type LlmModel } from '../api'
import { isConnectionError, messageOf } from '../errors'
import { addressPlaceholder, apiLabel, checkMessage } from '../llm'
import { modelStatus, needsKeyForCheck } from '../deviceRules'
import { Alert, Badge, ConfirmDialog, Dialog, Empty, Field, Icon, Menu, Segmented, Sheet, StateDot } from './ui'

type Result = { ok: boolean; text: string }

const STATUS_TEXT: Record<ReturnType<typeof modelStatus>, string> = { unchecked: '확인 전', connected: '연결됨', failed: '실패' }
const STATUS_TONE: Record<ReturnType<typeof modelStatus>, 'ok' | 'bad' | undefined> = { unchecked: undefined, connected: 'ok', failed: 'bad' }

export function LlmModelSection({
  projectId,
  models,
  onChanged,
  active = true,
}: {
  projectId: number
  models: LlmModel[]
  onChanged: () => void
  active?: boolean // 이 탭이 보이는 중인지. 숨기면 입력하던 키를 지운다.
}) {
  const [registering, setRegistering] = useState(false)
  const [keyFor, setKeyFor] = useState<LlmModel | null>(null)
  const [deleting, setDeleting] = useState<LlmModel | null>(null)
  const [results, setResults] = useState<Record<number, Result>>({})
  const [busyId, setBusyId] = useState<number | null>(null)
  const [error, setError] = useState<string | null>(null)

  // 탭을 옮기면 키 칸을 닫는다(입력한 키는 대화 상자와 함께 사라진다).
  if (!active && keyFor !== null) {
    setKeyFor(null)
  }

  async function check(model: LlmModel, key: string | undefined) {
    setBusyId(model.id)
    setError(null)
    try {
      const response: LlmCheckResult = await api.checkLlmModel(model.id, key)
      setResults((list) => ({ ...list, [model.id]: { ok: response.ok, text: checkMessage(response, null) } }))
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 502) {
        setResults((list) => ({ ...list, [model.id]: { ok: false, text: checkMessage(null, caught.message) } }))
      } else if (!isConnectionError(caught)) {
        setError(messageOf(caught))
      }
    } finally {
      setBusyId(null)
    }
  }

  function startCheck(model: LlmModel) {
    if (needsKeyForCheck(model)) {
      setKeyFor(model)
      return
    }
    void check(model, undefined)
  }

  async function remove(model: LlmModel) {
    setBusyId(model.id)
    setError(null)
    try {
      await api.deleteLlmModel(model.id)
      setDeleting(null)
      onChanged()
    } catch (caught) {
      setDeleting(null)
      if (!isConnectionError(caught)) {
        setError(messageOf(caught))
      }
    } finally {
      setBusyId(null)
    }
  }

  return (
    <div className="stack">
      {models.length > 0 && (
        <div className="toolbar">
          <div className="spacer" />
          <button type="button" className="primary" onClick={() => setRegistering(true)}>
            <Icon name="plus" />
            모델 등록
          </button>
        </div>
      )}
      {error !== null && <Alert tone="bad" title={error} />}

      {models.length === 0 ? (
        <Empty icon="server" title="LLM 모델이 없습니다" action={{ label: '모델 등록', primary: true, onClick: () => setRegistering(true) }} />
      ) : (
        <div className="card">
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th scope="col">이름</th>
                  <th scope="col">종류</th>
                  <th scope="col">모델</th>
                  <th scope="col">주소</th>
                  <th scope="col">상태</th>
                  <th scope="col" className="tight">
                    <span className="sr-only">작업</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {models.map((model) => {
                  const result = results[model.id]
                  const status = modelStatus(result)
                  return (
                    <tr key={model.id}>
                      <td className="long">
                        <span className="cell-main">{model.name}</span>
                        {model.needs_key && <span className="cell-sub">키 필요</span>}
                      </td>
                      <td className="nowrap">{apiLabel(model.api)}</td>
                      <td className="long">{model.model}</td>
                      <td className="long">
                        {model.base_url} {model.external && <Badge tone="warn">외부</Badge>}
                      </td>
                      <td>
                        {busyId === model.id ? <StateDot tone="busy">확인하는 중</StateDot> : <StateDot tone={STATUS_TONE[status]}>{STATUS_TEXT[status]}</StateDot>}
                        {result !== undefined && busyId !== model.id && <span className="cell-sub">{result.text.replace(/^연결됨\. /, '')}</span>}
                      </td>
                      <td className="tight">
                        <Menu
                          label={`${model.name} 작업`}
                          trigger={<Icon name="more" />}
                          items={[
                            {
                              label: '연결 확인',
                              ariaLabel: `${model.name} 연결 확인`,
                              disabled: busyId === model.id,
                              onSelect: () => startCheck(model),
                            },
                            { label: '삭제', ariaLabel: `${model.name} 삭제`, danger: true, onSelect: () => setDeleting(model) },
                          ]}
                        />
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {registering && (
        <LlmModelSheet
          projectId={projectId}
          onClose={() => setRegistering(false)}
          onCreated={() => {
            setRegistering(false)
            onChanged()
          }}
        />
      )}

      {keyFor !== null && (
        <KeyDialog
          model={keyFor}
          busy={busyId === keyFor.id}
          onClose={() => setKeyFor(null)}
          onCheck={(key) => {
            const model = keyFor
            setKeyFor(null)
            void check(model, key)
          }}
        />
      )}

      {deleting !== null && (
        <DeleteModelDialog
          model={deleting}
          busy={busyId === deleting.id}
          onConfirm={() => void remove(deleting)}
          onCancel={() => setDeleting(null)}
        />
      )}
    </div>
  )
}

// 모델 삭제 확인. 지난 측정 결과는 남는다(삭제는 모델 줄만 지운다).
function DeleteModelDialog({ model, busy, onConfirm, onCancel }: { model: LlmModel; busy: boolean; onConfirm: () => void; onCancel: () => void }) {
  return (
    <ConfirmDialog
      title={`'${model.name}' 삭제`}
      message="지난 측정 결과는 남습니다."
      confirmLabel={busy ? '삭제 중…' : '삭제'}
      tone="danger"
      confirmAria={`${model.name} 삭제 확인`}
      busy={busy}
      onConfirm={onConfirm}
      onCancel={onCancel}
    />
  )
}

// 키 칸 하나짜리 대화 상자. 키는 이 상자의 상태에만 있고, 상자가 닫히면 사라진다.
function KeyDialog({ model, busy, onClose, onCheck }: { model: LlmModel; busy: boolean; onClose: () => void; onCheck: (key: string) => void }) {
  const [key, setKey] = useState('')
  return (
    <Dialog
      title={`${model.name} 연결 확인`}
      onClose={onClose}
      footer={
        <>
          <button type="button" onClick={onClose}>
            취소
          </button>
          <button type="submit" form="llm-key-form" className="primary" disabled={busy || key === ''}>
            {busy ? '확인 중…' : '연결 확인'}
          </button>
        </>
      }
    >
      <form
        id="llm-key-form"
        onSubmit={(event) => {
          event.preventDefault()
          onCheck(key)
        }}
      >
      <Field label="API 키" name="key">
        {(control) => (
          <input
            {...control}
            type="password"
            autoComplete="new-password"
            placeholder="API 키 (저장하지 않음)"
            value={key}
            data-autofocus
            onChange={(event) => setKey(event.target.value)}
          />
        )}
      </Field>
      </form>
    </Dialog>
  )
}

// 모델 등록 옆 칸. 저장한 뒤 목록을 다시 읽는다.
// 모델 등록 칸. 새 측정 칸에서도 연다(등록되면 그 모델을 고른 채 돌아간다).
export function LlmModelSheet({
  projectId,
  onClose,
  onCreated,
}: {
  projectId: number
  onClose: () => void
  onCreated: (created: LlmModel) => void
}) {
  const [name, setName] = useState('')
  const [apiKind, setApiKind] = useState<LlmApi>('ollama')
  const [baseUrl, setBaseUrl] = useState('')
  const [model, setModel] = useState('')
  const [needsKey, setNeedsKey] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [listKey, setListKey] = useState('') // 모델 불러오기에만 쓴다. 저장하지 않고 이 칸을 닫으면 사라진다
  const [listing, setListing] = useState(false)
  const [listed, setListed] = useState<{ models: string[]; truncated: boolean } | null>(null)
  const [listError, setListError] = useState<string | null>(null)
  const formId = useId()

  async function loadNames() {
    setListing(true)
    setListError(null)
    try {
      const result = await api.fetchLlmModelNames({
        api: apiKind,
        base_url: baseUrl.trim(),
        ...(needsKey && listKey !== '' ? { api_key: listKey } : {}),
      })
      setListed(result)
    } catch (caught) {
      setListed(null)
      setListError(messageOf(caught)) // 서버 문장에는 키가 없다
    } finally {
      setListing(false)
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const created = await api.createLlmModel(projectId, {
        name: name.trim(),
        api: apiKind,
        base_url: baseUrl.trim(),
        model: model.trim(),
        needs_key: needsKey,
      })
      onCreated(created)
    } catch (caught) {
      setError(messageOf(caught)) // 끊겼을 때의 위쪽 안내는 칸에 가려지므로 여기에도 보인다
    } finally {
      setBusy(false)
    }
  }

  return (
    <Sheet
      title="모델 등록"
      onClose={onClose}
      footer={
        <>
          <button type="button" onClick={onClose}>
            취소
          </button>
          <button type="submit" form={formId} className="primary" disabled={busy}>
            {busy ? '등록 중…' : '등록'}
          </button>
        </>
      }
    >
      <form id={formId} className="stack" onSubmit={submit}>
        {error !== null && <Alert tone="bad" title={error} />}
        <Field label="이름" name="name">
          {(control) => <input {...control} data-autofocus value={name} onChange={(event) => setName(event.target.value)} required />}
        </Field>
        <div className="field">
          <span className="label" aria-hidden="true">
            종류
          </span>
          <Segmented<LlmApi>
            label="종류"
            value={apiKind}
            options={[
              { value: 'ollama', label: apiLabel('ollama') },
              { value: 'openai', label: apiLabel('openai') },
            ]}
            onChange={setApiKind}
          />
        </div>
        <Field label="주소" name="url">
          {(control) => (
            <input
              {...control}
              value={baseUrl}
              placeholder={addressPlaceholder(apiKind)}
              onChange={(event) => setBaseUrl(event.target.value)}
              required
            />
          )}
        </Field>
        <Field label="모델 이름" name="model">
          {(control) => <input {...control} value={model} onChange={(event) => setModel(event.target.value)} required />}
        </Field>
        <label className="check">
          <input type="checkbox" checked={needsKey} onChange={(event) => setNeedsKey(event.target.checked)} />
          API 키가 필요함
        </label>
        {needsKey && (
          <Field label="API 키(모델 불러오기에만 씀, 저장하지 않음)" name="listKey">
            {(control) => (
              <input
                {...control}
                type="password"
                value={listKey}
                onChange={(event) => setListKey(event.target.value)}
                autoComplete="new-password"
              />
            )}
          </Field>
        )}
        <div className="row">
          <button type="button" onClick={() => void loadNames()} disabled={listing || baseUrl.trim() === ''}>
            {listing ? '불러오는 중…' : '모델 불러오기'}
          </button>
        </div>
        {listError !== null && <p className="field-error" role="alert">{listError}</p>}
        {listed !== null && listed.models.length === 0 && <p>서버에 모델이 없습니다.</p>}
        {listed !== null && listed.models.length > 0 && (
          <Field label="서버의 모델" name="listed">
            {(control) => (
              <select {...control} value={model} onChange={(event) => setModel(event.target.value)}>
                <option value="">고르세요</option>
                {listed.models.map((name) => (
                  <option key={name} value={name}>
                    {name}
                  </option>
                ))}
              </select>
            )}
          </Field>
        )}
        {listed?.truncated === true && <p>목록이 많아 500개까지만 보입니다.</p>}
      </form>
    </Sheet>
  )
}
