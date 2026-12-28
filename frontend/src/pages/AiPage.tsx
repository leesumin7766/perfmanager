// "AI로 설정" 화면(#/ai). 사람은 위에서 아래로 읽고, AI는 같은 화면의 글과 단추를 쓴다.
// 설정안 검사와 적용은 서버가 한다. 이 화면은 글을 보내고 결과를 보일 뿐이다.

import { useEffect, useState } from 'react'
import { api, type Device, type PlanCheck, type Project, type RunInfo } from '../api'
import example from '../ai/plan-example.json'
import exampleLlm from '../ai/plan-example-llm.json'
import exampleLoad from '../ai/plan-example-load.json'
import { AI_ERRORS, AI_PAGES, AI_RULES, AI_STEPS, FIELDS } from '../ai/guide'
import { promptText } from '../ai/plan'
import { ErrorText } from '../components/common'
import { isConnectionError, messageOf } from '../errors'
import { routeHref } from '../route'

type Mode = 'setup' | 'all'

const MODE_LABEL: Record<Mode, string> = {
  setup: '설정만 맡기기 (기본): 준비만 하고 사용자가 직접 시작합니다',
  all: '모두 맡기기: 준비, 시작, 결과 정리까지 합니다',
}

const EXAMPLES: { title: string; text: string }[] = [
  { title: '기본 예시(장비, 선, 모델, 장비만 측정)', text: JSON.stringify(example, null, 2) },
  { title: 'LLM 응답 비교 예시', text: JSON.stringify(exampleLlm, null, 2) },
  { title: '부하 테스트 예시', text: JSON.stringify(exampleLoad, null, 2) },
]

// 검사 표의 종류 이름. 화면에는 영어 이름을 보이지 않는다.
const KIND_NAME: Record<string, string> = {
  project: '프로젝트',
  device: '장비',
  link: '선',
  llm_model: 'LLM 모델',
  run: '준비된 측정',
}

export function AiPage() {
  const [mode, setMode] = useState<Mode>('setup')
  const [copyNote, setCopyNote] = useState('')
  const [planText, setPlanText] = useState('')
  const [checked, setChecked] = useState<PlanCheck | null>(null)
  const [checkedText, setCheckedText] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState<{ run: RunInfo | null; projects: { project: Project; devices: Device[] }[] } | null>(null)
  const origin = window.location.origin
  const prompt = promptText(origin, mode)
  const canApply = checked !== null && checked.ok && checkedText === planText

  useEffect(() => {
    document.title = 'AI로 설정 - perfmanager'
  }, [])

  // 지금 상태: 진행 중인 측정과 프로젝트 목록(장비 이름 포함)
  useEffect(() => {
    let cancelled = false
    Promise.all([api.activeRun().catch(() => null), api.listProjects()])
      .then(async ([run, projects]) => {
        const rows = await Promise.all(
          projects.map(async (project) => ({ project, devices: await api.listDevices(project.id).catch(() => []) })),
        )
        if (!cancelled) {
          setStatus({ run, projects: rows })
        }
      })
      .catch(() => undefined) // 연결 안내는 위쪽 막대가 맡는다
    return () => {
      cancelled = true
    }
  }, [])

  async function copyPrompt() {
    try {
      await navigator.clipboard.writeText(prompt)
      setCopyNote('복사했습니다. AI에게 붙여 넣으세요.')
    } catch {
      setCopyNote('복사하지 못했습니다. 아래 글을 직접 선택해서 복사하세요.')
    }
  }

  async function check() {
    setBusy(true)
    setError(null)
    const sent = planText
    try {
      const result = await api.planCheck(sent)
      setChecked(result)
      setCheckedText(sent)
    } catch (caught) {
      if (!isConnectionError(caught)) {
        setError(messageOf(caught))
      }
    } finally {
      setBusy(false)
    }
  }

  async function apply() {
    setBusy(true)
    setError(null)
    try {
      const result = await api.planApply(planText)
      setChecked(result)
      setCheckedText(planText)
      if (result.ok && result.project.id !== null) {
        window.location.hash = routeHref({ name: 'project', id: result.project.id })
      }
    } catch (caught) {
      if (!isConnectionError(caught)) {
        setError(messageOf(caught))
      }
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="ai-page">
      <h1>AI로 설정</h1>

      <section className="section" aria-labelledby="ai-ask">
        <h2 id="ai-ask">1. AI에게 시키기</h2>
        <p>
          AI에게 측정 구조를 만들어 달라고 하면, AI가 이 화면을 열어 장비와 측정 내용을 준비합니다. 설정만 맡기면 맵을 확인하고
          직접 시작합니다. 모두 맡기면 준비, 시작, 결과 정리까지 합니다.
        </p>
        <fieldset className="duration">
          <legend>방식</legend>
          {(Object.keys(MODE_LABEL) as Mode[]).map((item) => (
            <label key={item} className="check">
              <input type="radio" name="ai-mode" checked={mode === item} onChange={() => setMode(item)} /> {MODE_LABEL[item]}
            </label>
          ))}
        </fieldset>
        <p className="note">
          이 주소는 이 PC에서 도는 브라우저로만 열 수 있습니다. 클라우드의 원격 브라우저를 쓰는 AI는 이 주소에 접속하지 못합니다.
        </p>
        <label htmlFor="ai-prompt">AI에게 붙여 넣을 글</label>
        <textarea id="ai-prompt" className="ai-prompt" readOnly rows={8} value={prompt} />
        <div className="form-row">
          <button type="button" className="primary" onClick={copyPrompt}>
            복사
          </button>
          <span role="status">{copyNote}</span>
        </div>
      </section>

      <section className="section" aria-labelledby="ai-plan">
        <h2 id="ai-plan">2. 설정안</h2>
        <p className="note">AI가 만든 설정안 글을 여기에 붙여 넣고 "검사"를 누르세요. 글을 고치면 다시 검사해야 합니다.</p>
        <label htmlFor="ai-plan-text">설정안</label>
        <textarea
          id="ai-plan-text"
          rows={12}
          value={planText}
          onChange={(event) => {
            setPlanText(event.target.value)
            setChecked(null)
            setCheckedText(null)
          }}
        />
        <div className="form-row">
          <button type="button" onClick={check} disabled={busy || planText.trim() === ''}>
            검사
          </button>
          <button type="button" className="primary" onClick={apply} disabled={busy || !canApply}>
            적용
          </button>
          {busy && <span role="status">처리하는 중입니다.</span>}
        </div>
        <ErrorText message={error} />
        {checked !== null && (
          <div className="section-gap" aria-live="polite">
            {checked.ok ? (
              <p role="status">문제가 없습니다. "적용"을 누르면 아래 내용이 만들어지거나 바뀝니다.</p>
            ) : (
              <div role="alert">
                <p>다음 문제를 고친 뒤 다시 검사하세요.</p>
                <ul>
                  {checked.errors.map((text) => (
                    <li key={text}>{text}</li>
                  ))}
                </ul>
              </div>
            )}
            {checked.notes.length > 0 && (
              <ul>
                {checked.notes.map((text) => (
                  <li key={text}>{text}</li>
                ))}
              </ul>
            )}
            {checked.changes.length > 0 && (
              <table>
                <caption>만들 것과 바꿀 것</caption>
                <thead>
                  <tr>
                    <th scope="col">종류</th>
                    <th scope="col">할 일</th>
                    <th scope="col">이름</th>
                    <th scope="col">내용</th>
                  </tr>
                </thead>
                <tbody>
                  {checked.changes.map((change, index) => (
                    <tr key={`${change.kind}-${change.name}-${index}`}>
                      <td>{KIND_NAME[change.kind] ?? change.kind}</td>
                      <td>{ACTION_LABEL[change.action]}</td>
                      <td>{change.name}</td>
                      <td>{change.detail}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        )}
      </section>

      <section className="section" aria-labelledby="ai-status">
        <h2 id="ai-status">3. 지금 상태</h2>
        {status === null ? (
          <p>불러오는 중입니다.</p>
        ) : (
          <>
            <p>
              {status.run
                ? `진행 중인 측정: ${status.run.name} (측정 화면: #/runs/${status.run.id})`
                : '진행 중인 측정이 없습니다.'}
            </p>
            {status.projects.length === 0 ? (
              <p>프로젝트가 없습니다.</p>
            ) : (
              <ul>
                {status.projects.map(({ project, devices }) => (
                  <li key={project.id}>
                    {project.name} (번호 {project.id}, 주소 #/projects/{project.id}): 장비{' '}
                    {devices.length > 0 ? devices.map((device) => device.name).join(', ') : '없음'}
                  </li>
                ))}
              </ul>
            )}
          </>
        )}
      </section>

      <section className="section" aria-labelledby="ai-guide">
        <h2 id="ai-guide">4. AI를 위한 안내</h2>
        <h3>할 일의 순서</h3>
        <ol>
          {AI_STEPS.map((text) => (
            <li key={text}>{text}</li>
          ))}
        </ol>
        <h3>화면의 주소</h3>
        <ul>
          {AI_PAGES.map((page) => (
            <li key={page.label}>
              {page.label}: <code>{page.path}</code>
            </li>
          ))}
        </ul>
        <h3>설정안의 항목</h3>
        <p>
          설정안은 JSON 글 하나입니다. 최상위 항목은 format, project, devices, links, llm_models, run입니다. 설정안으로는 아무것도
          지울 수 없고, 이름이 같은 장비와 모델은 적은 칸만 바꿉니다.
        </p>
        <table>
          <caption>항목, 필수 여부, 규칙</caption>
          <thead>
            <tr>
              <th scope="col">항목</th>
              <th scope="col">필수</th>
              <th scope="col">규칙</th>
            </tr>
          </thead>
          <tbody>
            {FIELDS.map((row) => (
              <tr key={row.path}>
                <td>
                  <code>{row.path}</code>
                </td>
                <td>{row.need}</td>
                <td>{row.rule}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <h3>예시</h3>
        {EXAMPLES.map((item) => (
          <div key={item.title}>
            <h4>{item.title}</h4>
            <pre className="ai-example">{item.text}</pre>
          </div>
        ))}
        <h3>자주 나는 오류</h3>
        <ul>
          {AI_ERRORS.map((text) => (
            <li key={text}>{text}</li>
          ))}
        </ul>
        <h3>결과를 읽는 곳</h3>
        <p>측정 화면의 표와 그래프에서 읽습니다. 측정 공백, 연결되지 않은 장비, 시작하지 못한 장비는 측정 화면에 따로 나옵니다.</p>
        <h3>AI가 지킬 것</h3>
        <ul>
          {AI_RULES.map((text) => (
            <li key={text}>{text}</li>
          ))}
        </ul>
      </section>
    </div>
  )
}

const ACTION_LABEL: Record<PlanCheck['changes'][number]['action'], string> = {
  create: '만들기',
  update: '바꾸기',
  same: '그대로',
}
