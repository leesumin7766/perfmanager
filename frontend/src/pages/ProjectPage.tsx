import { useEffect, useRef, useState, type KeyboardEvent } from 'react'
import { api, type Device, type DeviceLink, type LlmModel, type Project } from '../api'
import { DeviceSection } from '../components/DeviceSection'
import { LlmModelSection } from '../components/LlmModelSection'
import { MapView } from '../components/MapView'
import { RunList } from '../components/RunList'
import { RunStartForm } from '../components/RunStartForm'
import { Crumbs, ErrorRetry, ErrorText, HomeLink } from '../components/common'
import { isConnectionError, messageOf } from '../errors'
import { dashIfEmpty } from '../format'
import { useOnReconnect } from '../hooks'
import { routeHref, PROJECT_TABS, type ProjectTab } from '../route'
import { nextTabIndex } from '../ui'

// 기간이 하나라도 있을 때만 "기간" 줄을 보여 준다.
function periodText(project: Project): string | null {
  if (!project.start_date && !project.end_date) {
    return null
  }
  return `${dashIfEmpty(project.start_date)} ~ ${dashIfEmpty(project.end_date)}`
}

const TAB_LABEL: Record<ProjectTab, string> = { map: '맵', runs: '측정', devices: '장비', llm: 'LLM 모델' }

// 프로젝트 화면. 탭 네 개는 모두 그려 두고 숨긴다. 그래서 입력하던 값과 연결 확인 결과가 탭을 옮겨도 남는다.
// 비밀번호와 키는 탭을 옮기거나 양식을 접을 때 각 영역이 지운다(active 값으로 알린다).
export function ProjectPage({ id, tab }: { id: number; tab?: ProjectTab }) {
  const [project, setProject] = useState<Project | null>(null)
  const [devices, setDevices] = useState<Device[]>([])
  const [models, setModels] = useState<LlmModel[]>([])
  const [links, setLinks] = useState<DeviceLink[]>([])
  // 고른 장비는 맵과 측정 탭이 함께 쓴다. 기본은 모두 고른 것이므로 고르지 않은 장비만 기억한다.
  const [unchosenIds, setUnchosenIds] = useState<number[]>([])
  const [error, setError] = useState<string | null>(null)
  const [loaded, setLoaded] = useState(false)
  const [version, setVersion] = useState(0)
  const [runFormOpen, setRunFormOpen] = useState(false)
  const chosenIds = devices.filter((device) => !unchosenIds.includes(device.id)).map((device) => device.id)
  const setChosenIds = (ids: number[]) =>
    setUnchosenIds(devices.filter((device) => !ids.includes(device.id)).map((device) => device.id))
  const tabRefs = useRef<(HTMLButtonElement | null)[]>([])
  const reload = () => setVersion((value) => value + 1)
  useOnReconnect(reload)

  useEffect(() => {
    let cancelled = false
    Promise.all([api.getProject(id), api.listDevices(id), api.listLlmModels(id), api.listLinks(id)]).then(
      ([nextProject, nextDevices, nextModels, nextLinks]) => {
        if (!cancelled) {
          setProject(nextProject)
          setDevices(nextDevices)
          setModels(nextModels)
          setLinks(nextLinks)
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

  function goTab(next: ProjectTab) {
    window.location.hash = routeHref({ name: 'project', id, tab: next })
  }

  function onTabKey(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    const next = nextTabIndex(PROJECT_TABS.length, index, event.key)
    if (next !== index) {
      event.preventDefault()
      tabRefs.current[next]?.focus()
      goTab(PROJECT_TABS[next])
    }
  }

  if (!loaded) {
    return <p>불러오는 중입니다.</p>
  }
  if (!project) {
    return (
      <>
        <ErrorRetry message={error} onRetry={reload} />
        {!error && <p>아직 내용을 불러오지 못했습니다. 연결되면 자동으로 다시 읽습니다.</p>}
        <HomeLink />
      </>
    )
  }
  const period = periodText(project)
  const selected: ProjectTab = tab !== undefined && PROJECT_TABS.includes(tab) ? tab : 'map'
  return (
    <>
      <Crumbs items={[{ label: '프로젝트 목록', href: routeHref({ name: 'home' }) }, { label: project.name }]} />
      <h1>{project.name}</h1>
      {period && <p>기간: {period}</p>}
      <ErrorText message={error} />

      <div role="tablist" aria-label="프로젝트 화면" className="tabs">
        {PROJECT_TABS.map((item, index) => (
          <button
            key={item}
            ref={(element) => {
              tabRefs.current[index] = element
            }}
            type="button"
            role="tab"
            id={`tab-${item}`}
            aria-selected={selected === item}
            aria-controls={`panel-${item}`}
            tabIndex={selected === item ? 0 : -1}
            className="tab"
            onClick={() => goTab(item)}
            onKeyDown={(event) => onTabKey(event, index)}
          >
            {TAB_LABEL[item]}
          </button>
        ))}
      </div>

      <div role="tabpanel" id="panel-map" aria-labelledby="tab-map" hidden={selected !== 'map'}>
        <MapView
          key={id}
          projectId={id}
          devices={devices}
          links={links}
          chosenIds={chosenIds}
          onChosenChange={setChosenIds}
          onChanged={reload}
          active={selected === 'map'}
        />
      </div>

      <div role="tabpanel" id="panel-runs" aria-labelledby="tab-runs" hidden={selected !== 'runs'}>
        <section className="section">
          <div className="form-row">
            <h2>측정</h2>
            <button
              type="button"
              className={runFormOpen ? undefined : 'primary'}
              aria-expanded={runFormOpen}
              onClick={() => setRunFormOpen(!runFormOpen)}
            >
              {runFormOpen ? '양식 닫기' : '새 측정'}
            </button>
          </div>
          {devices.length === 0 && (
            <div className="notice section-gap">
              <p>
                측정할 장비가 없습니다. 장비를 등록하거나, 장비 없이 할 수 있는 작업(LLM 응답 비교, 부하 테스트)을 고르세요.
              </p>
              <button type="button" onClick={() => goTab('devices')}>
                장비 등록하러 가기
              </button>
            </div>
          )}
          <RunStartForm
            projectId={id}
            devices={devices}
            models={models}
            chosenIds={chosenIds}
            onChosenChange={setChosenIds}
            open={runFormOpen}
            active={selected === 'runs'}
          />
          <div className="run-list-area">
            <RunList projectId={id} />
          </div>
        </section>
      </div>

      <div role="tabpanel" id="panel-devices" aria-labelledby="tab-devices" hidden={selected !== 'devices'}>
        <DeviceSection projectId={id} devices={devices} onChanged={reload} active={selected === 'devices'} />
      </div>

      <div role="tabpanel" id="panel-llm" aria-labelledby="tab-llm" hidden={selected !== 'llm'}>
        <LlmModelSection projectId={id} models={models} onChanged={reload} active={selected === 'llm'} />
      </div>
    </>
  )
}
