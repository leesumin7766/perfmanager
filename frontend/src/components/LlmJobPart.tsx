import { useId } from 'react'
import type { LlmModel } from '../api'
import { apiLabel, changeModels, changePrompts, MAX_MODELS, MAX_PROMPTS, MAX_PROMPT_CHARS, MAX_REPEAT, MAX_TIMEOUT_SEC, MIN_TIMEOUT_SEC, needsConsent, plannedRequests, type JobForm } from '../llm'

// 측정 시작의 "LLM 응답 비교" 부분. 상태는 부모(측정 시작 양식)가 들고, 여기서는 보여 주고 바꾸기만 한다.
export function LlmJobPart({
  models,
  value,
  onChange,
}: {
  models: LlmModel[]
  value: JobForm
  onChange: (next: JobForm) => void
}) {
  const ids = { repeat: useId(), maxTokens: useId(), temperature: useId(), timeout: useId(), consent: useId() }
  const selected = models.filter((model) => value.modelIds.includes(model.id))
  const external = selected.filter((model) => model.external)
  const filledPrompts = value.prompts.filter((prompt) => prompt.trim() !== '').length

  function toggleModel(id: number, checked: boolean) {
    const next = checked ? [...value.modelIds, id] : value.modelIds.filter((item) => item !== id)
    onChange(changeModels(value, next))
  }

  function setPrompt(index: number, text: string) {
    onChange(changePrompts(value, value.prompts.map((item, position) => (position === index ? text : item))))
  }

  return (
    <fieldset className="llm-job">
      <legend>LLM 응답 비교</legend>

      <span>모델</span>
      {models.length === 0 ? (
        <p>모델이 없습니다. 위의 "LLM 모델"에서 먼저 등록하세요.</p>
      ) : (
        <fieldset className="device-picks">
          <legend className="sr-only">비교할 모델</legend>
          {models.map((model) => (
            <label key={model.id} className="check">
              <input
                type="checkbox"
                checked={value.modelIds.includes(model.id)}
                disabled={!value.modelIds.includes(model.id) && value.modelIds.length >= MAX_MODELS}
                onChange={(event) => toggleModel(model.id, event.target.checked)}
              />{' '}
              {model.name} ({apiLabel(model.api)})
              {model.external && <span className="badge"> 외부 서버</span>}
              {model.needs_key && <span className="note"> · API 키 필요</span>}
            </label>
          ))}
        </fieldset>
      )}

      <span>질문</span>
      <div className="prompts">
        {value.prompts.map((prompt, index) => (
          <PromptRow
            key={index}
            index={index}
            value={prompt}
            canRemove={value.prompts.length > 1}
            onChange={(text) => setPrompt(index, text)}
            onRemove={() => onChange(changePrompts(value, value.prompts.filter((_item, position) => position !== index)))}
          />
        ))}
        <button
          type="button"
          disabled={value.prompts.length >= MAX_PROMPTS}
          onClick={() => onChange(changePrompts(value, [...value.prompts, '']))}
        >
          질문 추가
        </button>
        <p className="note">질문 {filledPrompts}개 / 최대 {MAX_PROMPTS}개</p>
      </div>

      <div className="form-grid">
        <label htmlFor={ids.repeat}>반복 횟수</label>
        <input
          id={ids.repeat}
          type="number"
          min={1}
          max={MAX_REPEAT}
          value={value.repeat}
          onChange={(event) => onChange({ ...value, repeat: event.target.value })}
        />

        <label htmlFor={ids.maxTokens}>최대 출력 토큰 (선택)</label>
        <input
          id={ids.maxTokens}
          type="number"
          min={1}
          max={32768}
          value={value.maxTokens}
          placeholder="비우면 모델의 기본값"
          onChange={(event) => onChange({ ...value, maxTokens: event.target.value })}
        />

        <label htmlFor={ids.temperature}>temperature (선택)</label>
        <input
          id={ids.temperature}
          type="number"
          min={0}
          max={2}
          step={0.1}
          value={value.temperature}
          placeholder="비우면 모델의 기본값"
          onChange={(event) => onChange({ ...value, temperature: event.target.value })}
        />

        <label htmlFor={ids.timeout}>답변 제한 시간(초)</label>
        <input
          id={ids.timeout}
          type="number"
          min={MIN_TIMEOUT_SEC}
          max={MAX_TIMEOUT_SEC}
          value={value.timeoutSec}
          onChange={(event) => onChange({ ...value, timeoutSec: event.target.value })}
        />
      </div>

      {needsConsent(selected) && (
        <div className="warning">
          <p>고른 모델 가운데 외부 서버가 있습니다. 이 질문을 외부 서버로 보냅니다.</p>
          <ul>
            {external.map((model) => (
              <li key={model.id}>
                {model.name}: <code>{model.base_url}</code>
              </li>
            ))}
          </ul>
          <label htmlFor={ids.consent} className="check">
            <input
              id={ids.consent}
              type="checkbox"
              checked={value.allowExternal}
              onChange={(event) => onChange({ ...value, allowExternal: event.target.checked })}
            />{' '}
            이 질문을 외부 서버로 보내도 됩니다
          </label>
        </div>
      )}

      {selected
        .filter((model) => model.needs_key)
        .map((model) => (
          <KeyField
            key={model.id}
            model={model}
            value={value.apiKeys[model.id] ?? ''}
            onChange={(text) => onChange({ ...value, apiKeys: { ...value.apiKeys, [model.id]: text } })}
          />
        ))}

      <p className="note">
        보낼 요청 수: {plannedRequests(value, models) ?? '-'}개 (모델 × 질문 × 반복)
      </p>
    </fieldset>
  )
}

function PromptRow({
  index,
  value,
  canRemove,
  onChange,
  onRemove,
}: {
  index: number
  value: string
  canRemove: boolean
  onChange: (text: string) => void
  onRemove: () => void
}) {
  const id = useId()
  return (
    <div className="prompt-row">
      <label htmlFor={id}>질문 {index + 1}</label>
      <textarea id={id} rows={3} value={value} onChange={(event) => onChange(event.target.value)} />
      <p className="note">
        {value.length.toLocaleString('ko-KR')}자 / {MAX_PROMPT_CHARS.toLocaleString('ko-KR')}자
      </p>
      {canRemove && (
        <button type="button" onClick={onRemove}>
          질문 {index + 1} 삭제
        </button>
      )}
    </div>
  )
}

// 키는 입력한 값만 메모리에 둔다. 측정 시작이 끝나면 부모가 비운다.
function KeyField({ model, value, onChange }: { model: LlmModel; value: string; onChange: (text: string) => void }) {
  const id = useId()
  return (
    <div className="form-row">
      <label htmlFor={id}>{model.name} API 키 (저장하지 않음)</label>
      <input id={id} type="password" autoComplete="new-password" value={value} onChange={(event) => onChange(event.target.value)} />
    </div>
  )
}
