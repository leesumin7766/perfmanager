import { useEffect, useState, type FormEvent } from 'react'
import { api, type Project } from '../api'
import { ErrorRetry, ErrorText } from '../components/common'
import { ConfirmDialog, Dialog, Empty, Field, Icon, Menu, Skeleton } from '../components/ui'
import { toast } from '../components/toastStore'
import { messageOf, isConnectionError } from '../errors'
import { useOnReconnect } from '../hooks'
import { routeHref } from '../route'

// 프로젝트 목록. 등록은 대화 상자 하나로 하고, 등록하면 그 프로젝트로 간다. 삭제는 확인을 거친다.
export function ProjectsPage() {
  useEffect(() => {
    document.title = '프로젝트 - perfmanager'
  }, [])
  const [projects, setProjects] = useState<Project[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [version, setVersion] = useState(0)
  const [creating, setCreating] = useState(false)
  const [name, setName] = useState('')
  const [createError, setCreateError] = useState<string | null>(null)
  const [deleting, setDeleting] = useState<Project | null>(null)
  const [busy, setBusy] = useState(false)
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

  function closeCreate() {
    setCreating(false)
    setName('')
    setCreateError(null)
  }

  async function create(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setCreateError(null)
    try {
      const created = await api.createProject({ name })
      closeCreate()
      toast('프로젝트를 등록했습니다.')
      window.location.hash = routeHref({ name: 'project', id: created.id })
    } catch (caught) {
      if (!isConnectionError(caught)) {
        setCreateError(messageOf(caught))
      }
    } finally {
      setBusy(false)
    }
  }

  async function remove(project: Project) {
    setBusy(true)
    setError(null)
    try {
      await api.deleteProject(project.id)
      setDeleting(null)
      toast('프로젝트를 삭제했습니다.')
      reload()
    } catch (caught) {
      setDeleting(null)
      if (!isConnectionError(caught)) {
        setError(messageOf(caught))
      }
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="stack">
      <div className="page-head">
        <div className="page-title">
          <h1>프로젝트</h1>
        </div>
        <div className="page-actions">
          <button type="button" className="primary" onClick={() => setCreating(true)}>
            <Icon name="plus" />
            새 프로젝트
          </button>
        </div>
      </div>

      {projects === null && error === null && <Skeleton lines={3} />}
      {projects === null && error !== null && <ErrorRetry message={error} onRetry={reload} />}
      {projects !== null && error !== null && <ErrorText message={error} />}

      {projects !== null && projects.length === 0 && (
        <Empty icon="server" title="프로젝트가 없습니다" action={{ label: '새 프로젝트', primary: true, onClick: () => setCreating(true) }} />
      )}

      {projects !== null && projects.length > 0 && (
        <div className="card">
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th scope="col">이름</th>
                  <th scope="col">등록일</th>
                  <th scope="col">
                    <span className="sr-only">작업</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {projects.map((project) => (
                  <tr key={project.id}>
                    <td className="long">
                      <a className="cell-main" href={routeHref({ name: 'project', id: project.id })}>
                        {project.name}
                      </a>
                    </td>
                    <td className="nowrap">{project.created_at.slice(0, 10)}</td>
                    <td className="tight">
                      <Menu
                        label={`${project.name} 작업`}
                        trigger={<Icon name="more" />}
                        items={[{ label: '삭제', ariaLabel: `${project.name} 삭제`, danger: true, onSelect: () => setDeleting(project) }]}
                      />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {creating && (
        <Dialog
          title="새 프로젝트"
          onClose={closeCreate}
          footer={
            <>
              <button type="button" onClick={closeCreate}>
                취소
              </button>
              <button type="submit" form="create-project" className="primary" disabled={busy}>
                {busy ? '등록 중…' : '등록'}
              </button>
            </>
          }
        >
          <form id="create-project" className="stack" onSubmit={create}>
            <Field label="이름" error={createError}>
              {(control) => (
                <input {...control} data-autofocus value={name} onChange={(event) => setName(event.target.value)} required />
              )}
            </Field>
          </form>
        </Dialog>
      )}

      {deleting !== null && (
        <DeleteDialog project={deleting} busy={busy} onConfirm={() => void remove(deleting)} onCancel={() => setDeleting(null)} />
      )}
    </div>
  )
}

// 삭제 확인. 되돌릴 수 없으므로 처음 초점은 취소다(ConfirmDialog).
function DeleteDialog({ project, busy, onConfirm, onCancel }: { project: Project; busy: boolean; onConfirm: () => void; onCancel: () => void }) {
  return (
    <ConfirmDialog
      title={`'${project.name}' 삭제`}
      message="측정 결과와 원본 로그도 함께 삭제됩니다. 되돌릴 수 없습니다."
      confirmLabel={busy ? '삭제 중…' : '삭제'}
      tone="danger"
      confirmAria={`${project.name} 삭제 확인`}
      busy={busy}
      onConfirm={onConfirm}
      onCancel={onCancel}
    />
  )
}
