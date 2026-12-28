import { useEffect, useId, useState, type FormEvent } from 'react'
import { api, type Project } from '../api'
import { ErrorRetry, ErrorText } from '../components/common'
import { messageOf, isConnectionError } from '../errors'
import { dashIfEmpty } from '../format'
import { useOnReconnect } from '../hooks'
import { routeHref } from '../route'

export function ProjectsPage() {
  useEffect(() => {
    document.title = '프로젝트 - perfmanager'
  }, [])
  const [projects, setProjects] = useState<Project[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [name, setName] = useState('')
  const [startDate, setStartDate] = useState('')
  const [endDate, setEndDate] = useState('')
  const [confirmId, setConfirmId] = useState<number | null>(null)
  const [version, setVersion] = useState(0)
  // 등록 양식: 등록한 프로젝트가 없으면 처음부터 열려 있다. 버튼을 누르면 열고 닫는다.
  const [formOpen, setFormOpen] = useState<boolean | null>(null)
  const nameId = useId()
  const startId = useId()
  const endId = useId()
  const reload = () => setVersion((value) => value + 1)
  useOnReconnect(reload)

  useEffect(() => {
    let cancelled = false
    api.listProjects().then(
      (list) => {
        if (!cancelled) {
          setProjects(list)
          setError(null)
        }
      },
      (caught: unknown) => {
        // 연결 문제는 위쪽 안내가 알린다. 보이던 목록은 그대로 둔다.
        if (!cancelled && !isConnectionError(caught)) {
          setError(messageOf(caught))
        }
      },
    )
    return () => {
      cancelled = true
    }
  }, [version])

  const showForm = formOpen ?? (projects !== null && projects.length === 0)

  async function create(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await api.createProject({
        name,
        start_date: startDate || undefined,
        end_date: endDate || undefined,
      })
      setName('')
      setStartDate('')
      setEndDate('')
      setFormOpen(false)
      reload()
    } catch (caught) {
      if (!isConnectionError(caught)) {
        setError(messageOf(caught))
      }
    } finally {
      setBusy(false)
    }
  }

  async function remove(id: number) {
    setBusy(true)
    setError(null)
    try {
      await api.deleteProject(id)
      setConfirmId(null)
      reload()
    } catch (caught) {
      if (!isConnectionError(caught)) {
        setError(messageOf(caught))
      }
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <h1>프로젝트 목록</h1>
      <p className="note">
        perfmanager는 PC와 서버의 성능을 측정하고 비교하는 프로그램입니다. 프로젝트 하나에 장비와 측정을 묶어 관리합니다.
      </p>
      <ErrorText message={error} />

      <section className="section">
        <div className="form-row">
          <h2>프로젝트</h2>
          <button
            type="button"
            className={showForm ? undefined : 'primary'}
            aria-expanded={showForm}
            onClick={() => setFormOpen(!showForm)}
          >
            {showForm ? '등록 닫기' : '새 프로젝트'}
          </button>
        </div>


        <div className="section-gap">
          {projects === null && error === null && <p>불러오는 중입니다.</p>}
          {projects === null && error !== null && <ErrorRetry message={error} onRetry={reload} />}
          {projects !== null && projects.length === 0 && <p>등록된 프로젝트가 없습니다. 위의 양식으로 첫 프로젝트를 등록하세요.</p>}
          {projects !== null && projects.length > 0 && (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th scope="col">이름</th>
                    <th scope="col">시작일</th>
                    <th scope="col">종료일</th>
                    <th scope="col">작업</th>
                  </tr>
                </thead>
                <tbody>
                  {projects.map((project) => (
                    <tr key={project.id}>
                      <td className="long">
                        <a href={routeHref({ name: 'project', id: project.id })}>{project.name}</a>
                      </td>
                      <td>{dashIfEmpty(project.start_date)}</td>
                      <td>{dashIfEmpty(project.end_date)}</td>
                      <td>
                        {confirmId === project.id ? (
                          <div className="confirm">
                            <p>측정 결과와 원본 로그도 함께 삭제됩니다. 되돌릴 수 없습니다.</p>
                            <button type="button" className="danger" onClick={() => remove(project.id)} disabled={busy} aria-label={`${project.name} 삭제 확인`}>
                              삭제 확인
                            </button>{' '}
                            <button type="button" onClick={() => setConfirmId(null)} disabled={busy} aria-label={`${project.name} 삭제 취소`}>
                              취소
                            </button>
                          </div>
                        ) : (
                          <button type="button" className="danger" onClick={() => setConfirmId(project.id)} disabled={busy} aria-label={`${project.name} 삭제`}>
                            삭제
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <form onSubmit={create} className="form-grid section-gap" hidden={!showForm}>
          <h3>새 프로젝트</h3>
          <label htmlFor={nameId}>이름</label>
          <input id={nameId} value={name} onChange={(event) => setName(event.target.value)} required />
          <label htmlFor={startId}>시작일(선택)</label>
          <input id={startId} type="date" value={startDate} onChange={(event) => setStartDate(event.target.value)} />
          <label htmlFor={endId}>종료일(선택)</label>
          <input id={endId} type="date" value={endDate} onChange={(event) => setEndDate(event.target.value)} />
          <div>
            <button type="submit" className="primary" disabled={busy}>
              등록
            </button>
          </div>
        </form>
      </section>
    </>
  )
}
