import type { LlmModel } from '../api'
import { apiLabel, changeModels, changePrompts, EXAMPLE_PROMPTS, MAX_MODELS, MAX_PROMPTS, MAX_PROMPT_CHARS, MAX_REPEAT, MAX_TIMEOUT_SEC, MIN_TIMEOUT_SEC, needsConsent, type JobForm } from '../llm'
import type { FieldErrors } from '../startForm'
import { Alert, Badge, Empty, Field, Icon } from './ui'

// 측정 시작의 "LLM 응답 비교" 부분: 모델, 질문, 반복, 외부 서버 확인, API 키. 상태는 부모(측정 시작)가 가지고, 여기서는 보여 주고 바꾸기만 한다.
// 고급 설정(최대 출력 토큰, temperature, 답변 제한 시간)은 LlmAdvancedFields로 따로 쓴다.
export function LlmJobPart({
  models,
  value,
  onChange,
  onRegister,
  errors,
}: {
  models: LlmModel[]
  value: JobForm
  onChange: (next: JobForm) => void
  onRegister: () => void
  errors: FieldErrors
}) {
  const selected = models.filter((model) => value.modelIds.includes(model.id))
  const external = selected.filter((model) => model.external)

  function toggleModel(id: number, checked: boolean) {
    const next = checked ? [...value.modelIds, id] : value.modelIds.filter((item) => item !== id)
    onChange(changeModels(value, next))
  }

  function setPrompt(index: number, text: string) {
    onChange(changePrompts(value, value.prompts.map((item, position) => (position === index ? text : item))))
  }

  return (
    <div className="stack">
      <div data-field="model">
        <fieldset className="group">
          <legend>비교할 모델</legend>
          {models.length === 0 ? (
            <Empty icon="server" title="LLM 모델이 없습니다" />
          ) : (
            <div className="device-lines" role="group" aria-label="비교할 모델">
              {models.map((model) => {
                const checked = value.modelIds.includes(model.id)
                return (
                  <div key={model.id} className="device-line">
                    <label className="check">
                      <input
                        type="checkbox"
                        checked={checked}
                        disabled={!checked && value.modelIds.length >= MAX_MODELS}
                        onChange={(event) => toggleModel(model.id, event.target.checked)}
                      />
                      <span>
                        {model.name}
                        <span className="cell-sub">{apiLabel(model.api)}</span>
                      </span>
                    </label>
                    {model.external && <Badge tone="warn">외부</Badge>}
                    {/* 키는 화면 메모리에만 둔다. 시작이 끝나면 부모가 비운다 */}
                    {checked && model.needs_key && (
                      <span data-field="key">
                        <input
                          type="password"
                          autoComplete="new-password"
                          aria-label={`${model.name} API 키`}
                          aria-invalid={errors.key?.includes(`'${model.name}'`) ? true : undefined}
                          placeholder="API 키 (저장하지 않음)"
                          value={value.apiKeys[model.id] ?? ''}
                          onChange={(event) => onChange({ ...value, apiKeys: { ...value.apiKeys, [model.id]: event.target.value } })}
                        />
                      </span>
                    )}
                  </div>
                )
              })}
            </div>
          )}
          {errors.model !== undefined && <p className="field-error" role="alert">{errors.model}</p>}
          {errors.key !== undefined && <p className="field-error" role="alert">{errors.key}</p>}
                  <div className="row">
            <button type="button" onClick={onRegister}>
              <Icon name="plus" />
              모델 등록
            </button>
          </div>
        </fieldset>
      </div>

      <fieldset className="group" data-field="prompt">
        <legend>질문</legend>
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
        {errors.prompt !== undefined && <p className="field-error" role="alert">{errors.prompt}</p>}
        <div className="row">
          <button type="button" disabled={value.prompts.length >= MAX_PROMPTS} onClick={() => onChange(changePrompts(value, [...value.prompts, '']))}>
            <Icon name="plus" />
            질문 추가
          </button>
          {value.prompts.every((prompt) => prompt.trim() === '') && (
            <button type="button" onClick={() => onChange(changePrompts(value, [...EXAMPLE_PROMPTS]))}>
              예시 넣기
            </button>
          )}
        </div>
      </fieldset>

      <div className="fields">
        <Field label="반복 횟수" name="repeat" error={errors.repeat ?? null}>
          {(control) => (
            <input {...control} type="number" min={1} max={MAX_REPEAT} value={value.repeat} onChange={(event) => onChange({ ...value, repeat: event.target.value })} />
          )}
        </Field>
      </div>

      {needsConsent(selected) && (
        <Alert
          tone="warn"
          title="질문이 외부 서버로 나갑니다"
          actions={
            <label className="check" data-field="external">
              <input type="checkbox" checked={value.allowExternal} onChange={(event) => onChange({ ...value, allowExternal: event.target.checked })} />
              이 질문을 외부 서버로 보내도 됩니다
            </label>
          }
        >
          <ul>
            {external.map((model) => (
              <li key={model.id}>
                {model.name}: <code>{model.base_url}</code>
              </li>
            ))}
          </ul>
          {errors.external !== undefined && <span className="field-error">{errors.external}</span>}
        </Alert>
      )}
    </div>
  )
}

// 고급 설정 안의 LLM 칸. 값이 비어 있으면 모델의 기본값을 쓴다.
export function LlmAdvancedFields({ value, onChange, errors }: { value: JobForm; onChange: (next: JobForm) => void; errors: FieldErrors }) {
  return (
    <div className="fields">
      <Field label="최대 출력 토큰" name="maxTokens" error={errors.maxTokens ?? null}>
        {(control) => (
          <input
            {...control}
            type="number"
            min={1}
            max={32768}
            value={value.maxTokens}
            placeholder="모델 기본값"
            onChange={(event) => onChange({ ...value, maxTokens: event.target.value })}
          />
        )}
      </Field>
      <Field label="temperature" name="temperature" error={errors.temperature ?? null}>
        {(control) => (
          <input
            {...control}
            type="number"
            min={0}
            max={2}
            step={0.1}
            value={value.temperature}
            placeholder="모델 기본값"
            onChange={(event) => onChange({ ...value, temperature: event.target.value })}
          />
        )}
      </Field>
      <Field label="답변 제한 시간(초)" name="timeout" error={errors.timeout ?? null}>
        {(control) => (
          <input
            {...control}
            type="number"
            min={MIN_TIMEOUT_SEC}
            max={MAX_TIMEOUT_SEC}
            value={value.timeoutSec}
            onChange={(event) => onChange({ ...value, timeoutSec: event.target.value })}
          />
        )}
      </Field>
    </div>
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
  const label = `질문 ${index + 1}`
  // 글자 수는 상한의 90%를 넘을 때만 보인다
  const nearLimit = value.length > MAX_PROMPT_CHARS * 0.9
  return (
    <div className="row">
      <textarea aria-label={label} placeholder={label} rows={3} value={value} onChange={(event) => onChange(event.target.value)} />
      {nearLimit && (
        <span className="muted">
          {value.length.toLocaleString('ko-KR')}자 / {MAX_PROMPT_CHARS.toLocaleString('ko-KR')}자
        </span>
      )}
      {canRemove && (
        <button type="button" className="icon-only ghost" aria-label={`${label} 삭제`} title={`${label} 삭제`} onClick={onRemove}>
          <Icon name="trash" />
        </button>
      )}
    </div>
  )
}
