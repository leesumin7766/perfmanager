import { useEffect, useState } from 'react'
import { api, type Device, type LlmModel, type Project } from '../api'
import { DeviceSection } from '../components/DeviceSection'
import { LlmModelSection } from '../components/LlmModelSection'
import { RunList } from '../components/RunList'
import { RunStartForm } from '../components/RunStartForm'
import { ErrorText, HomeLink, Section } from '../components/common'
import { isConnectionError, messageOf } from '../errors'
import { dashIfEmpty } from '../format'
import { useOnReconnect } from '../hooks'

// 기간이 하나라도 있을 때만 "기간" 줄을 보여 준다.
function periodText(project: Project): string | null {
  if (!project.start_date && !project.end_date) {
    return null
  }
  return `${dashIfEmpty(project.start_date)} ~ ${dashIfEmpty(project.end_date)}`
}

export function ProjectPage({ id }: { id: number }) {
  const [project, setProject] = useState<Project | null>(null)
  const [devices, setDevices] = useState<Device[]>([])
  const [models, setModels] = useState<LlmModel[]>([])
  const [error, setError] = useState<string | null>(null)
  const [loaded, setLoaded] = useState(false)
  const [version, setVersion] = useState(0)
  const reload = () => setVersion((value) => value + 1)
  useOnReconnect(reload)

  useEffect(() => {
    let cancelled = false
    Promise.all([api.getProject(id), api.listDevices(id), api.listLlmModels(id)]).then(
      ([nextProject, nextDevices, nextModels]) => {
        if (!cancelled) {
          setProject(nextProject)
          setDevices(nextDevices)
          setModels(nextModels)
          setError(null)
          setLoaded(true)
        }
      },
      (caught: unknown) => {
        if (cancelled || isConnectionError(caught)) {
          // 연결 문제: 보이던 내용을 그대로 두고, 위쪽 안내가 알린다.
          if (!cancelled) {
            setLoaded(true)
          }
          return
        }
        setProject(null)
        setError(messageOf(caught))
        setLoaded(true)
      },
    )
    return () => {
      cancelled = true
    }
  }, [id, version])

  if (!loaded) {
    return <p>불러오는 중입니다.</p>
  }
  if (!project) {
    return (
      <>
        <ErrorText message={error} />
        {!error && <p>아직 내용을 불러오지 못했습니다. 연결되면 자동으로 다시 읽습니다.</p>}
        <HomeLink />
      </>
    )
  }
  const period = periodText(project)
  return (
    <>
      <h1>{project.name}</h1>
      {period && <p>기간: {period}</p>}
      <ErrorText message={error} />
      <DeviceSection projectId={id} devices={devices} onChanged={reload} />
      <LlmModelSection projectId={id} models={models} onChanged={reload} />
      <Section title="측정 시작">
        <RunStartForm projectId={id} devices={devices} models={models} />
      </Section>
      <Section title="측정 목록">
        <RunList projectId={id} />
      </Section>
      <HomeLink />
    </>
  )
}
