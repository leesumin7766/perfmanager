import { useEffect, useRef, useState, type KeyboardEvent } from 'react'
import type { StoredPlan } from '../api'
import { changedConnectionIds, shouldApplyQuiet } from '../refresh'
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
  const [prefill, setPrefill] = useState<StoredPlan | null>(null) // 준비된 측정을 양식에 채울 때 쓴다
  const [prefillKey, setPrefillKey] = useState(0) // 새 준비된 측정을 고르면 양식을 새로 그린다
  // 다시 읽을 때 접속 정보가 바뀐 장비만 연결 상태를 지운다. ids는 장비 번호, n은 신호 번호다.
  const [resetSignal, setResetSignal] = useState<{ ids: number[]; n: number }>({ ids: [], n: 0 })
  const devicesRef = useRef<Device[]>([])
  const modelsRef = useRef<LlmModel[]>([])
  const linksRef = useRef<DeviceLink[]>([])
  const versionRef = useRef(version)
  const chosenIds = devices.filter((device) => !unchosenIds.includes(device.id)).map((device) => device.id)
  const setChosenIds = (ids: number[]) =>
    setUnchosenIds(devices.filter((device) => !ids.includes(device.id)).map((device) => device.id))
  const tabRefs = useRef<(HTMLButtonElement | null)[]>([])
  const reload = () => setVersion((value) => value + 1)

  useEffect(() => {
    devicesRef.current = devices
    modelsRef.current = models
    linksRef.current = links
    versionRef.current = version
  }, [devices, models, links, version])

  useEffect(() => {
    document.title = project ? `${project.name} - perfmanager` : 'perfmanager'
  }, [project])

  // 보이는 동안 10초마다, 그리고 창에 초점이 돌아올 때 다시 읽는다. 지금 화면과 다를 때만 다시 그린다.
  // 읽는 동안 사용자가 바꾼 것이 있으면 그 응답은 버린다. 이 화면을 떠나면 늦은 응답도 버린다.
  useEffect(() => {
    let active = true
    function quietRefresh() {
      if (document.visibilityState !== 'visible') {
        return
      }
      const startVersion = versionRef.current
      Promise.all([api.listDevices(id), api.listLlmModels(id), api.listLinks(id)]).then(
        ([nextDevices, nextModels, nextLinks]) => {
          if (!active) {
            return
          }
          const nowVersion = versionRef.current
          if (shouldApplyQuiet(devicesRef.current, nextDevices, startVersion, nowVersion)) {
            const changed = changedConnectionIds(devicesRef.current, nextDevices)
            setDevices(nextDevices)
            if (changed.length > 0) {
              setResetSignal((signal) => ({ ids: changed, n: signal.n + 1 }))
            }
          }
          if (shouldApplyQuiet(modelsRef.current, nextModels, startVersion, nowVersion)) {
            setModels(nextModels)
          }
          if (shouldApplyQuiet(linksRef.current, nextLinks, startVersion, nowVersion)) {
            setLinks(nextLinks)
          }
        },
        () => undefined, // 연결이 끊기면 보이던 내용을 그대로 둔다
      )
    }
    const timer = window.setInterval(quietRefresh, 10000)
    window.addEventListener('focus', quietRefresh)
    return () => {
      active = false
      window.clearInterval(timer)
      window.removeEventListener('focus', quietRefresh)
    }
  }, [id])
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
          planVersion={version}
          resetSignal={resetSignal}
          onPlanConfirm={(plan) => {
            setPrefill(plan)
            setPrefillKey((key) => key + 1)
            setChosenIds(plan.devices.map((device) => device.id))
            setRunFormOpen(true)
            goTab('runs')
          }}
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
            key={prefillKey}
            projectId={id}
            devices={devices}
            models={models}
            chosenIds={chosenIds}
            onChosenChange={setChosenIds}
            open={runFormOpen}
            active={selected === 'runs'}
            prefill={prefill}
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
