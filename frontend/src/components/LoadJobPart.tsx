import { useEffect, useId, useRef, useState } from 'react'
import { api, type LoadTools } from '../api'
import { isConnectionError, messageOf } from '../errors'
import { addVariable, changeScript, changeSimple, changeToolPath, changeUseFile, checkFor, currentPaths, fillToolPaths, isSimple, missingItems, removeVariable, trimPath, updateVariable, type LoadCheck, type LoadForm } from '../load'
import { scriptCheckKey } from '../startCheck'
import { ErrorText } from './common'
import { ToolDownload } from './ToolDownload'
import { useLoadTools } from './useLoadTools'

// 부하 측정 입력: 도구, 도구 확인, 시나리오, 대상 이름, 변수, 확인란. 값은 화면 상태에만 있다(저장은 상위 화면이 한다).
export function LoadJobPart({
  value,
  onChange,
  onTools,
}: {
  value: LoadForm
  onChange: (next: LoadForm) => void
  onTools: (tools: LoadTools) => void // 도구가 있는지 읽은 결과. 시작 단추가 검사에 쓴다
}) {
  const ids = {
    tool: useId(),
    toolPath: useId(),
    scriptPath: useId(),
    target: useId(),
    confirm: useId(),
    mode: useId(),
  }
  const [check, setCheck] = useState<LoadCheck | null>(null)
  const [checkError, setCheckError] = useState<string | null>(null)
  const [checkKey, setCheckKey] = useState<string | null>(null)
  const [checking, setChecking] = useState(false)
  // 시나리오 파일 확인(24단계): 경로 칸을 벗어날 때, 도구를 바꿀 때, 양식을 열 때 확인한다. 비어 있으면 확인하지 않는다.
  const [scriptCheck, setScriptCheck] = useState<{ key: string; ok: boolean; error: string | null } | null>(null)
  const scriptRequest = useRef<string | null>(null) // 마지막으로 보낸 확인. 늦게 온 다른 경로의 답은 버린다
  const latest = useRef(value)
  useEffect(() => {
    latest.current = value
  })
  const paths = currentPaths(value)
  const version = checkFor(value, check)
  const currentKey = `${value.tool}|${trimPath(paths.toolPath)}`
  const shownError = checkKey === currentKey ? checkError : null
  const isK6 = value.tool === 'k6'
  const simple = isSimple(value)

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
      await api.checkLoadScript({ tool: form.tool, script_path: path })
      if (scriptRequest.current === key) {
        setScriptCheck({ key, ok: true, error: null })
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

  // 도구를 바꾸거나 양식을 열 때 확인한다. 시작 뒤 값은 최신 값을 쓴다(효과는 도구가 바뀔 때만 다시 건다).
  useEffect(() => {
    const timer = window.setTimeout(() => {
      if (!isSimple(latest.current)) {
        void runScriptCheck(latest.current)
      }
    }, 0)
    return () => window.clearTimeout(timer)
    // 도구와 방식이 바뀔 때만 다시 확인한다. 경로 칸은 벗어날 때 확인한다.
  }, [value.tool, simple])
  const shownScript = scriptCheck !== null && scriptCheck.key === scriptCheckKey(value.tool, trimPath(paths.scriptPath)) ? scriptCheck : null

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

  return (
    <fieldset className="llm-job load-job group">
      <legend>부하 도구 설정</legend>

      <p className="note">도구는 위의 "함께 할 작업"에서 고릅니다({isK6 ? 'k6' : 'JMeter'}). 도구마다 경로를 따로 기억합니다.</p>
      {tools !== null ? (
        <ToolDownload
          tools={tools}
          missing={missing}
          error={toolsError}
          onDownload={(items) => void download(items)}
          onCancel={() => void cancel()}
        />
      ) : (
        <ErrorText message={toolsError} />
      )}
      <div className="form-grid">
        <label htmlFor={ids.toolPath}>{isK6 ? 'k6.exe 파일 경로' : 'JMeter 폴더 경로'}</label>
        <div className="inline-form">
          <input
            id={ids.toolPath}
            value={paths.toolPath}
            onChange={(event) => onChange(changeToolPath(value, event.target.value))}
            placeholder={isK6 ? 'C:\\tools\\k6\\k6.exe' : 'C:\\tools\\apache-jmeter'}
            autoComplete="off"
            spellCheck={false}
          />
          <button type="button" onClick={() => void runCheck(value)} disabled={checking || trimPath(paths.toolPath) === ''}>
            {checking ? '확인하는 중' : '도구 확인'}
          </button>
        </div>
      </div>
      <p className="note">
        {isK6
          ? 'k6는 이 파일을 직접 실행합니다. 파일 이름은 k6.exe여야 합니다.'
          : 'JMeter는 bin\\ApacheJMeter.jar가 있는 폴더를 씁니다. Java는 이 PC에 설치된 것을 먼저 쓰고, 없으면 내려받은 것을 씁니다.'}{' '}
        탐색기에서 "경로로 복사"를 하면 앞뒤에 큰따옴표가 붙습니다. 앞뒤의 큰따옴표와 공백은 자동으로 뗍니다.
      </p>
      {version !== null && <p role="status">도구 확인: {version}</p>}
      <ErrorText message={shownError} />

      {!isK6 && (
        <div className="form-row" role="radiogroup" aria-label="시나리오 방식">
          <label className="check">
            <input type="radio" name={ids.mode} checked={simple} onChange={() => onChange(changeUseFile(value, false))} /> 주소만 넣기
          </label>
          <label className="check">
            <input type="radio" name={ids.mode} checked={!simple} onChange={() => onChange(changeUseFile(value, true))} /> 시나리오
            파일(.jmx) 쓰기
          </label>
        </div>
      )}
      <div className="form-grid">
        {simple ? (
          <SimplePart value={value} onChange={onChange} />
        ) : (
          <>
            <label htmlFor={ids.scriptPath}>시나리오 파일 경로</label>
            <div className="inline-form">
              <input
                id={ids.scriptPath}
                value={paths.scriptPath}
                onChange={(event) => onChange(changeScript(value, event.target.value))}
                onBlur={() => void runScriptCheck(value)}
                placeholder={isK6 ? 'D:\\scenario\\main.js' : 'D:\\scenario\\plan.jmx'}
                autoComplete="off"
                spellCheck={false}
              />
            </div>
            <p className="note">
              {isK6 ? '.js, .ts, .mjs 파일입니다.' : '.jmx 파일입니다.'} 브라우저는 파일의 전체 경로를 알려 주지 않아 직접 입력합니다.
            </p>
            {shownScript !== null && shownScript.ok && <p role="status">시나리오 파일을 확인했습니다.</p>}
            <ErrorText message={shownScript !== null && !shownScript.ok ? shownScript.error : null} />
          </>
        )}

        <label htmlFor={ids.target}>대상 이름(선택)</label>
        <input
          id={ids.target}
          value={value.targetName}
          onChange={(event) => onChange({ ...value, targetName: event.target.value })}
          placeholder={simple ? '비우면 주소의 서버 이름' : '비우면 시나리오 파일 이름'}
        />
      </div>

      {!simple && (
        <fieldset className="section-gap group">
          <legend>변수</legend>
          <p className="note">
            값은 저장하지 않습니다. "결과에서 가리기"를 켠 변수의 값 칸은 글자를 가립니다. 비밀번호나 토큰은 이 기능을 켜세요. 가리는
            변수의 값이 비어 있으면 시작하지 않습니다. 주소나 사용자 수처럼 비밀이 아닌 값은 끄세요. 그래야 요청 이름이 그대로 보입니다.
          </p>
          <p className="note">
            도구가 쓴 원본 결과 파일(result.csv)은 가리지 않으므로, 시나리오가 주소에 비밀 값을 넣으면 그 파일에 남습니다.
          </p>
          {value.variables.length > 0 && (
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
                          />{' '}
                          가리기
                        </label>
                      </td>
                      <td>
                        <button type="button" onClick={() => onChange(removeVariable(value, variable.id))}>
                          <span aria-hidden="true">삭제</span>
                          <span className="sr-only">변수 {index + 1} 삭제</span>
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <button type="button" className="section-gap" onClick={() => onChange(addVariable(value))}>
            변수 추가
          </button>
        </fieldset>
      )}

      <div className="warning section-gap">
        <p>부하를 줘도 되는 대상인지 확인하세요. 서버가 아닌 곳에 과한 부하를 주면 문제가 될 수 있습니다.</p>
        <label className="check" htmlFor={ids.confirm}>
          <input
            id={ids.confirm}
            type="checkbox"
            checked={value.confirmed}
            onChange={(event) => onChange({ ...value, confirmed: event.target.checked })}
          />{' '}
          부하를 줘도 되는 대상입니다.
        </label>
      </div>
    </fieldset>
  )
}

// 주소만 넣는 시험의 입력(JMeter). 서버가 이 값으로 시나리오를 만든다.
function SimplePart({ value, onChange }: { value: LoadForm; onChange: (next: LoadForm) => void }) {
  const ids = { url: useId(), users: useId(), seconds: useId(), think: useId() }
  const { url, users, seconds, think } = value.simple
  return (
    <>
      <label htmlFor={ids.url}>시험할 주소</label>
      <input
        id={ids.url}
        type="url"
        value={url}
        onChange={(event) => onChange(changeSimple(value, { url: event.target.value }))}
        placeholder="https://example.com/index.do"
        autoComplete="off"
        spellCheck={false}
      />
      <label htmlFor={ids.users}>동시 접속자 수</label>
      <input
        id={ids.users}
        type="number"
        min={1}
        max={1000}
        value={users}
        onChange={(event) => onChange(changeSimple(value, { users: event.target.value }))}
      />
      <label htmlFor={ids.seconds}>시험 시간(초)</label>
      <input
        id={ids.seconds}
        type="number"
        min={1}
        max={86400}
        value={seconds}
        onChange={(event) => onChange(changeSimple(value, { seconds: event.target.value }))}
      />
      <label htmlFor={ids.think}>요청 사이 쉬는 시간(초)</label>
      <input
        id={ids.think}
        type="number"
        min={0}
        max={60}
        step="any"
        value={think}
        onChange={(event) => onChange(changeSimple(value, { think: event.target.value }))}
      />
      <p className="note">
        접속자마다 이 주소를 열고 쉬기를 되풀이합니다. 0초로 두면 쉬지 않고 요청해 부하가 훨씬 커집니다. 접속자는 처음 몇 초(시험 시간의
        5분의 1, 최대 10초) 동안 나누어 들어옵니다. 페이지 안의 이미지와 CSS는 요청하지 않습니다. 사설 인증서를 쓰는 https 주소도 됩니다.
        주소는 측정 기록에 저장되므로 비밀번호나 토큰을 넣지 마세요.
      </p>
    </>
  )
}
