import { useEffect, useId, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { api, type LoadTools } from '../api'
import { isConnectionError, messageOf } from '../errors'
import {
  addVariable,
  changeScript,
  RECENT_SCENARIOS_KEY,
  readRecentScenarios,
  withFoundNames,
  changeSimple,
  changeToolPath,
  changeUseFile,
  checkFor,
  toolReady,
  currentPaths,
  fillToolPaths,
  isSimple,
  missingItems,
  removeVariable,
  trimPath,
  updateVariable,
  type LoadCheck,
  type LoadForm,
} from '../load'
import { scriptCheckKey } from '../startCheck'
import type { FieldErrors } from '../startForm'
import { Field, Icon, Segmented, Skeleton, Tip } from './ui'
import { ToolDownload } from './ToolDownload'
import { useLoadTools } from './useLoadTools'
import { ScenarioBrowser } from './ScenarioBrowser'

// 브라우저에 남긴 최근 시나리오 목록을 읽는다. 저장소를 쓸 수 없으면 빈 목록이다.
function recentStored(): string | null {
  try {
    return window.localStorage.getItem(RECENT_SCENARIOS_KEY)
  } catch {
    return null
  }
}

// 찾아보기는 고른 파일이 있는 폴더에서 시작한다(없으면 드라이브 목록)
function parentOf(path: string): string {
  const cut = Math.max(path.lastIndexOf('\\'), path.lastIndexOf('/'))
  return cut > 0 ? path.slice(0, cut) : ''
}
import { isSeries, parseUsers } from '../seriesRun'

// 측정 시작의 "부하 테스트" 부분. 도구, 주소 또는 시나리오 파일, 변수. 값은 화면 상태에만 있다(저장은 상위 화면이 한다).
// 도구 경로와 대상 이름은 상위 화면의 "고급 설정" 자리(advancedSlot)에 그린다. 시작 검사(23·24단계)와 기억 규칙은 load.ts와 그대로 같다.
export function LoadJobPart({
  value,
  onChange,
  onTools,
  onToolVerified,
  errors,
  advancedSlot,
  onOpenAdvanced,
}: {
  value: LoadForm
  onChange: (next: LoadForm) => void
  onTools: (tools: LoadTools) => void // 도구가 있는지 읽은 결과. 시작 단추가 검사에 쓴다
  onToolVerified?: (verified: { tool: 'k6' | 'jmeter'; path: string } | null) => void // 적은 도구 경로가 확인됐는지(null이면 확인 안 됨)
  errors: FieldErrors
  advancedSlot: HTMLElement | null
  onOpenAdvanced: () => void
}) {
  const [check, setCheck] = useState<LoadCheck | null>(null)
  const [browsing, setBrowsing] = useState(false) // 시나리오 찾아보기 칸을 열었다
  const [checkError, setCheckError] = useState<string | null>(null)
  const [checkKey, setCheckKey] = useState<string | null>(null)
  const [checking, setChecking] = useState(false)
  // 적은 도구 경로는 바뀔 때마다(잠깐 멈춘 뒤) 도구 확인을 한 번 한다. 준비됨은 확인이 끝난 뒤에만 보인다.
  const typedToolPath = trimPath(currentPaths(value).toolPath)
  const toolNow = value.tool
  useEffect(() => {
    if (typedToolPath === '') {
      return
    }
    const timer = window.setTimeout(async () => {
      setChecking(true)
      setCheckError(null)
      setCheckKey(`${toolNow}|${typedToolPath}`)
      try {
        const result = await api.checkLoadTool({ tool: toolNow, tool_path: typedToolPath })
        setCheck({ tool: toolNow, toolPath: typedToolPath, version: result.version })
      } catch (caught) {
        setCheck(null)
        if (!isConnectionError(caught)) {
          setCheckError(messageOf(caught))
        }
      } finally {
        setChecking(false)
      }
    }, 400)
    return () => window.clearTimeout(timer)
  }, [toolNow, typedToolPath])
  // 시나리오 파일 확인: 경로 칸을 벗어날 때, 도구나 방식을 바꿀 때, 양식을 열 때 확인한다. 비어 있으면 확인하지 않는다.
  const [scriptCheck, setScriptCheck] = useState<{ key: string; ok: boolean; error: string | null } | null>(null)
  const scriptRequest = useRef<string | null>(null) // 마지막으로 보낸 확인. 늦게 온 다른 경로의 답은 버린다
  const dismissedNames = useRef<string[]>([]) // 사용자가 지운 변수 이름. 다시 찾아도 넣지 않는다
  const recentListId = useId()
  const [recent] = useState(() => readRecentScenarios(recentStored()))
  const latest = useRef(value)
  const changeRef = useRef(onChange) // 확인이 끝났을 때 최신 바꾸기 함수를 부른다
  useEffect(() => {
    latest.current = value
    changeRef.current = onChange
  })
  const paths = currentPaths(value)
  const version = checkFor(value, check)
  // 확인이 끝난 경로를 시작 칸에 알린다(선택지의 준비 상태가 같은 판정을 쓴다)
  const verifiedPath = version !== null ? trimPath(paths.toolPath) : null
  useEffect(() => {
    onToolVerified?.(verifiedPath === null ? null : { tool: value.tool, path: verifiedPath })
  }, [onToolVerified, value.tool, verifiedPath])
  const currentKey = `${value.tool}|${trimPath(paths.toolPath)}`
  const shownError = checkKey === currentKey ? checkError : null
  const isK6 = value.tool === 'k6'
  const simple = isSimple(value)
  const toolName = isK6 ? 'k6' : 'JMeter'

  // 도구가 있으면 빈 경로를 채우고, 내려받기가 끝나면 실제로 실행되는지까지 확인한다.
  const { tools, error: toolsError, download, cancel } = useLoadTools(
    (next) => {
      onTools(next)
      const filled = fillToolPaths(value, next)
      if (filled !== value) {
        onChange(filled)
      }
    },
    (next) => {
      const filled = fillToolPaths(value, next)
      if (missingItems(filled, next).length === 0) {
        void runCheck(filled)
      }
    },
  )
  const missing = missingItems(value, tools)

  // 시나리오 파일이 시작할 때와 같은 규칙으로 맞는지 본다. 파일 내용은 읽지 않는다.
  async function runScriptCheck(form: LoadForm) {
    const path = trimPath(currentPaths(form).scriptPath)
    if (isSimple(form) || path === '') {
      return
    }
    const key = scriptCheckKey(form.tool, path)
    scriptRequest.current = key
    try {
      const result = await api.checkLoadScript({ tool: form.tool, script_path: path })
      if (scriptRequest.current === key) {
        setScriptCheck({ key, ok: true, error: null })
        // 파일에서 찾은 변수 이름 가운데 아직 없는 것만 빈 값으로 넣는다
        const now = latest.current
        if (now.tool === form.tool && trimPath(currentPaths(now).scriptPath) === path) {
          const next = withFoundNames(now, result.variables, dismissedNames.current)
          if (next !== now) {
            changeRef.current(next)
          }
        }
      }
    } catch (caught) {
      if (scriptRequest.current !== key) {
        return
      }
      if (isConnectionError(caught)) {
        setScriptCheck(null)
      } else {
        setScriptCheck({ key, ok: false, error: messageOf(caught) })
      }
    }
  }

  // 도구를 바꾸거나 양식을 열 때 확인한다(효과는 도구와 방식이 바뀔 때만 다시 건다).
  useEffect(() => {
    const timer = window.setTimeout(() => {
      if (!isSimple(latest.current)) {
        void runScriptCheck(latest.current)
      }
    }, 0)
    return () => window.clearTimeout(timer)
  }, [value.tool, simple])
  const shownScript =
    scriptCheck !== null && scriptCheck.key === scriptCheckKey(value.tool, trimPath(paths.scriptPath)) ? scriptCheck : null

  async function runCheck(form: LoadForm) {
    const tool = form.tool
    const toolPath = trimPath(currentPaths(form).toolPath)
    const key = `${tool}|${toolPath}`
    setChecking(true)
    setCheckError(null)
    setCheckKey(key)
    try {
      const result = await api.checkLoadTool({ tool, tool_path: toolPath })
      setCheck({ tool, toolPath, version: result.version })
    } catch (caught) {
      setCheck(null)
      if (!isConnectionError(caught)) {
        setCheckError(messageOf(caught))
      }
    } finally {
      setChecking(false)
    }
  }

  // "설치된 도구 쓰기"와 "바꾸기": 고급 설정을 펼치고 도구 경로로 초점을 옮긴다.
  function openToolPath() {
    onOpenAdvanced()
    window.setTimeout(() => document.querySelector<HTMLElement>('[data-field="toolPath"] input')?.focus(), 0)
  }

  const toolPathError = errors.toolPath ?? shownError ?? undefined
  const scriptError = errors.script ?? (shownScript !== null && !shownScript.ok ? shownScript.error : undefined)

  return (
    <div className="stack">
      {tools !== null ? (
        missing.length > 0 || tools.download.state === 'running' || toolsError !== null ? (
          <ToolDownload
            tools={tools}
            missing={missing}
            error={toolsError}
            onDownload={(items) => void download(items)}
            onCancel={() => void cancel()}
            onUseInstalled={openToolPath}
          />
        ) : (
          <div className="row" data-field="tool">
            {toolReady(paths.toolPath, tools.items[value.tool].path, version !== null ? paths.toolPath : null) ? (
              <span className="field-ok">
                <Icon name="check" /> {toolName} 준비됨
              </span>
            ) : shownError !== null ? (
              <span className="field-error" role="alert">
                {toolName} 확인 실패: {shownError}
              </span>
            ) : (
              <span>{toolName} 확인 중…</span>
            )}
            <button type="button" onClick={openToolPath}>
              바꾸기
            </button>
          </div>
        )
      ) : (
        <Skeleton lines={1} />
      )}
      {errors.tool !== undefined && missing.length > 0 && <p className="field-error" role="alert">{errors.tool}</p>}

      <Segmented
        label="시험 방식"
        value={simple ? 'simple' : 'file'}
        options={[
          { value: 'simple', label: '주소' },
          { value: 'file', label: '시나리오 파일' },
        ]}
        onChange={(next) => onChange(changeUseFile(value, next === 'file'))}
      />

      {simple ? (
        <SimpleFields value={value} onChange={onChange} errors={errors} />
      ) : (
        <div className="group">
          <Field label="시나리오 파일 경로" name="script" error={scriptError ?? null}>
            {(control) => (
              <div className="row path-row">
                <input
                  {...control}
                  value={paths.scriptPath}
                  onChange={(event) => onChange(changeScript(value, event.target.value))}
                  onBlur={() => void runScriptCheck(value)}
                  list={recentListId}
                  placeholder={isK6 ? 'D:\\scenario\\main.js' : 'D:\\scenario\\plan.jmx'}
                  autoComplete="off"
                  spellCheck={false}
                />
                <button type="button" onClick={() => setBrowsing(true)}>
                  찾아보기
                </button>
                <datalist id={recentListId}>
                  {recent[value.tool].map((path) => (
                    <option key={path} value={path} />
                  ))}
                </datalist>
              </div>
            )}
          </Field>
          {browsing && (
            <ScenarioBrowser
              tool={value.tool}
              start={parentOf(paths.scriptPath)}
              onClose={() => setBrowsing(false)}
              onPick={(path) => {
                setBrowsing(false)
                const next = changeScript(value, path)
                onChange(next)
                void runScriptCheck(next) // 경로를 고르면 파일이 시작할 때와 같은 규칙으로 확인한다
              }}
            />
          )}
          {shownScript !== null && shownScript.ok && (
            <span className="field-ok">
              <Icon name="check" /> 확인됨
            </span>
          )}
        </div>
      )}

      {!simple && (
        <fieldset className="group" data-field="variables">
          <legend>
            변수 <Tip label="변수">값은 저장하지 않습니다. 비밀번호나 토큰은 가리기를 켜 두세요.</Tip>
          </legend>
          {errors.variables !== undefined && <p className="field-error" role="alert">{errors.variables}</p>}
          {value.variables.length > 0 && (
            <div className="card">
              <div className="table-wrap">
                <table className="load-vars">
                  <thead>
                    <tr>
                      <th scope="col">이름</th>
                      <th scope="col">값</th>
                      <th scope="col">결과에서 가리기</th>
                      <th scope="col">
                        <span className="sr-only">삭제</span>
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {value.variables.map((variable, index) => (
                      <tr key={variable.id}>
                        <td>
                          <input
                            aria-label={`변수 ${index + 1} 이름`}
                            value={variable.name}
                            onChange={(event) => onChange(updateVariable(value, variable.id, { name: event.target.value }))}
                            autoComplete="off"
                            spellCheck={false}
                          />
                        </td>
                        <td>
                          <input
                            aria-label={`변수 ${index + 1} 값`}
                            type={variable.hide ? 'password' : 'text'}
                            value={variable.value}
                            placeholder={variable.auto === true ? '시나리오의 기본값' : undefined}
                            onChange={(event) => onChange(updateVariable(value, variable.id, { value: event.target.value }))}
                            autoComplete={variable.hide ? 'new-password' : 'off'}
                            spellCheck={false}
                          />
                        </td>
                        <td>
                          <label className="check">
                            <input
                              type="checkbox"
                              aria-label={`변수 ${index + 1} 가리기`}
                              checked={variable.hide}
                              onChange={(event) => onChange(updateVariable(value, variable.id, { hide: event.target.checked }))}
                            />
                            가리기
                          </label>
                        </td>
                        <td className="tight">
                          <button
                            type="button"
                            className="icon-only ghost"
                            aria-label={`변수 ${index + 1} 삭제`}
                            title={`변수 ${index + 1} 삭제`}
                            onClick={() => {
                              const name = variable.name.trim()
                              if (name !== '') {
                                dismissedNames.current = [...dismissedNames.current, name]
                              }
                              onChange(removeVariable(value, variable.id))
                            }}
                          >
                            <Icon name="trash" />
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
          <div>
            <button type="button" onClick={() => onChange(addVariable(value))}>
              <Icon name="plus" />
              변수 추가
            </button>
          </div>
        </fieldset>
      )}

      {advancedSlot !== null &&
        createPortal(
          <>
          <div className="group">
            <Field name="toolPath" label={isK6 ? 'k6.exe 파일 경로' : 'JMeter 폴더 경로'} error={toolPathError ?? null}>
              {(control) => (
                <div className="input-group">
                  <input
                    {...control}
                    value={paths.toolPath}
                    onChange={(event) => onChange(changeToolPath(value, event.target.value))}
                    placeholder={isK6 ? 'C:\\tools\\k6\\k6.exe' : 'C:\\tools\\apache-jmeter'}
                    autoComplete="off"
                    spellCheck={false}
                  />
                  <button type="button" onClick={() => void runCheck(value)} disabled={checking || trimPath(paths.toolPath) === ''}>
                    {checking ? '확인 중…' : '도구 확인'}
                  </button>
                </div>
              )}
            </Field>
            {version !== null && (
              <span className="field-ok">
                <Icon name="check" /> {version}
              </span>
            )}
          </div>
          <Field label="대상 이름" name="target" optional error={errors.target ?? null} tip="비우면 시나리오 파일이나 서버 이름을 씁니다.">
            {(control) => (
              <input
                {...control}
                value={value.targetName}
                onChange={(event) => onChange({ ...value, targetName: event.target.value })}
              />
            )}
          </Field>
          </>,
          advancedSlot,
        )}
    </div>
  )
}

// 주소만 넣는 시험의 입력(JMeter). 서버가 이 값으로 시나리오를 만든다. 칸마다 이름표가 있다.
function SimpleFields({ value, onChange, errors }: { value: LoadForm; onChange: (next: LoadForm) => void; errors: FieldErrors }) {
  const { url, users, seconds, think } = value.simple
  const [probe, setProbe] = useState<{ url: string; text: string } | null>(null) // 마지막 확인 결과(어떤 주소의 결과인지 함께)
  const [probing, setProbing] = useState(false)
  const target = url.trim()
  async function probeAddress() {
    setProbing(true)
    try {
      const next = await api.probeAddress(target)
      setProbe({ url: target, text: `${next.status} · ${next.elapsed_ms}ms` })
    } catch (caught) {
      setProbe({ url: target, text: messageOf(caught) })
    } finally {
      setProbing(false)
    }
  }
  const parsedUsers = parseUsers(users)
  const multi = parsedUsers.ok && isSeries(parsedUsers.users)
  return (
    <div className="fields">
      <div className="wide">
        <Field label="시험할 주소" name="url" error={errors.url ?? null} tip="주소는 측정 기록에 저장됩니다. 비밀번호나 토큰을 넣지 마세요.">
          {(control) => (
            <div className="row path-row">
              <input
                {...control}
                type="url"
                value={url}
                onChange={(event) => onChange(changeSimple(value, { url: event.target.value }))}
                placeholder="https://example.com/index.do"
                autoComplete="off"
                spellCheck={false}
              />
              <button type="button" disabled={target === '' || probing} onClick={() => void probeAddress()}>
                확인
              </button>
            </div>
          )}
        </Field>
        {probe !== null && probe.url === target && (
          <p className="browse-note" role="status">
            {probe.text}
          </p>
        )}
        <div className="request-choice">
          <Segmented
            label="요청 방식"
            value={value.simple.method}
            options={[
              { value: 'GET', label: 'GET' },
              { value: 'POST', label: 'POST' },
            ]}
            onChange={(method) => onChange(changeSimple(value, { method }))}
          />
          {value.simple.method === 'POST' && (
            <Segmented
              label="본문 종류"
              value={value.simple.bodyKind}
              options={[
                { value: 'json', label: 'JSON' },
                { value: 'form', label: '폼' },
              ]}
              onChange={(bodyKind) => onChange(changeSimple(value, { bodyKind }))}
            />
          )}
        </div>
        {value.simple.method === 'POST' && (
          <>
            <div className="wide">
              <Field
                label="본문"
                name="body"
                error={null}
                tip="본문은 저장하지 않습니다. 측정이 끝나면 시나리오 파일도 지웁니다."
              >
                {(control) => (
                  <textarea
                    {...control}
                    rows={6}
                    value={value.simple.body}
                    onChange={(event) => onChange(changeSimple(value, { body: event.target.value, bodyLost: false }))}
                    placeholder={value.simple.bodyKind === 'json' ? '{"name": "값"}' : 'a=1&b=2'}
                    spellCheck={false}
                  />
                )}
              </Field>
              {value.simple.bodyLost === true && value.simple.body.trim() === '' && (
                <p className="browse-note" role="status">본문을 다시 적으세요. 저장하지 않은 본문은 불러올 수 없습니다.</p>
              )}
            </div>
          </>
        )}
      </div>
      <Field label="동시 접속자 수" name="users" error={errors.users ?? null} tip="한 명만 넣으면 한 번 잽니다. 쉼표로 여러 명을 넣으면(예: 10, 50, 100) 차례로 잽니다.">
        {(control) => (
          <input
            {...control}
            type="text"
            inputMode="numeric"
            value={users}
            onChange={(event) => onChange(changeSimple(value, { users: event.target.value }))}
            placeholder="10"
            autoComplete="off"
          />
        )}
      </Field>
      <Field label="시험 시간(초)" name="seconds" error={errors.seconds ?? null}>
        {(control) => (
          <input {...control} type="number" min={1} max={86400} value={seconds} onChange={(event) => onChange(changeSimple(value, { seconds: event.target.value }))} />
        )}
      </Field>
      <Field label="요청 사이 쉬는 시간(초)" name="think" error={errors.think ?? null} tip="요청과 요청 사이에 쉬는 시간입니다. 0초면 부하가 훨씬 커집니다.">
        {(control) => (
          <input
            {...control}
            type="number"
            min={0}
            max={60}
            step="any"
            value={think}
            onChange={(event) => onChange(changeSimple(value, { think: event.target.value }))}
          />
        )}
      </Field>
      {multi && (
        <Field label="측정 사이 쉬는 시간(초)" name="rest" error={errors.rest ?? null} tip="접속자 수마다 측정이 끝난 뒤 이만큼 쉬고 다음을 시작합니다.">
          {(control) => (
            <input
              {...control}
              type="number"
              min={0}
              max={600}
              value={value.simple.rest}
              onChange={(event) => onChange(changeSimple(value, { rest: event.target.value }))}
            />
          )}
        </Field>
      )}
    </div>
  )
}
