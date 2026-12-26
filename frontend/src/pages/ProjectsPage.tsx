import { useEffect, useId, useState, type FormEvent } from 'react'
import { api, type Project } from '../api'
import { ErrorText } from '../components/common'
import { messageOf, isConnectionError } from '../errors'
import { dashIfEmpty } from '../format'
import { useOnReconnect } from '../hooks'
import { routeHref } from '../route'

export function ProjectsPage() {
  const [projects, setProjects] = useState<Project[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [name, setName] = useState('')
  const [startDate, setStartDate] = useState('')
  const [endDate, setEndDate] = useState('')
  const [confirmId, setConfirmId] = useState<number | null>(null)
  const [version, setVersion] = useState(0)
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
      <h1>프로젝트</h1>
      <ErrorText message={error} />

      <section className="section">
        <h2>새 프로젝트</h2>
        <form onSubmit={create} className="form-row">
          <label htmlFor={nameId}>이름</label>
          <input id={nameId} value={name} onChange={(event) => setName(event.target.value)} required />
          <label htmlFor={startId}>시작일(선택)</label>
          <input id={startId} type="date" value={startDate} onChange={(event) => setStartDate(event.target.value)} />
          <label htmlFor={endId}>종료일(선택)</label>
          <input id={endId} type="date" value={endDate} onChange={(event) => setEndDate(event.target.value)} />
          <button type="submit" disabled={busy}>
            등록
          </button>
        </form>
      </section>

      <section className="section">
        <h2>목록</h2>
        {projects === null && <p>아직 불러오지 못했습니다. 연결되면 자동으로 다시 읽습니다.</p>}
        {projects !== null && projects.length === 0 && <p>등록된 프로젝트가 없습니다.</p>}
        {projects !== null && projects.length > 0 && (
          <div className="table-wrap section-gap">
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
                    <td>
                      <a href={routeHref({ name: 'project', id: project.id })}>{project.name}</a>
                    </td>
                    <td>{dashIfEmpty(project.start_date)}</td>
                    <td>{dashIfEmpty(project.end_date)}</td>
                    <td>
                      {confirmId === project.id ? (
                        <div className="confirm">
                          <p>측정 결과와 원본 로그도 함께 삭제됩니다. 되돌릴 수 없습니다.</p>
                          <button type="button" onClick={() => remove(project.id)} disabled={busy}>
                            삭제 확인
                          </button>{' '}
                          <button type="button" onClick={() => setConfirmId(null)} disabled={busy}>
                            취소
                          </button>
                        </div>
                      ) : (
                        <button type="button" onClick={() => setConfirmId(project.id)} disabled={busy}>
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
      </section>
    </>
  )
}
