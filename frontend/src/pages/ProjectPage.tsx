import { useEffect, useRef, useState } from 'react'
import { changedConnectionIds, shouldApplyQuiet } from '../refresh'
import { api, type Device, type DeviceLink, type LlmModel, type Project } from '../api'
import { LlmModelSection } from '../components/LlmModelSection'
import { MapView } from '../components/MapView'
import { LlmModelSheet } from '../components/LlmModelSection'
import { RunList } from '../components/RunList'
import { StartSheet } from '../components/StartSheet'
import { chosenIdsOf, pcPendingOf, touchedAfterChange, type Touched } from '../chosen'
import { againPlanOf, conditionKey, conditionLabel, type AgainPlan, type RecentEntry } from '../again'
import { Crumbs, ErrorRetry, ErrorText, HomeLink } from '../components/common'
import { Skeleton, Tabs } from '../components/ui'
import { isConnectionError, messageOf } from '../errors'
import { useOnReconnect } from '../hooks'
import { nextName, type MapStatus } from '../map'
import { routeHref, type ProjectTab, type StartPrefill } from '../route'

// 탭 묶음: 장비(맵 또는 목록), 측정, LLM 모델. 주소의 ?tab=map과 ?tab=devices는 장비 탭 안의 보기다. 없으면 맵이다.
type Group = 'devices' | 'runs' | 'llm'

function groupOf(tab: ProjectTab | undefined): Group {
  if (tab === 'runs' || tab === 'llm') {
    return tab
  }
  return 'devices'
}

// 프로젝트 화면. 탭은 모두 그려 두고 숨긴다. 그래서 입력하던 값과 연결 확인 결과가 탭을 옮겨도 남는다.
// 측정 시작 칸(StartSheet)은 이 화면이 가지고, 맵과 측정 탭이 함께 연다.
export function ProjectPage({ id, tab, again, prefill }: { id: number; tab?: ProjectTab; again?: number; prefill?: StartPrefill }) {
  const [project, setProject] = useState<Project | null>(null)
  const [devices, setDevices] = useState<Device[]>([])
  const [models, setModels] = useState<LlmModel[]>([])
  const [links, setLinks] = useState<DeviceLink[]>([])
  const [statuses, setStatuses] = useState<Partial<Record<number, MapStatus>>>({})
  const [startOpen, setStartOpen] = useState(false)
  const [openedAt, setOpenedAt] = useState(0)
  // 측정 시작 칸을 여는 곳(맵, 측정 목록, 장비 목록)은 이 함수를 쓴다. 누른 시각을 함께 정한다.
  const [fingerprintIds, setFingerprintIds] = useState<number[]>([]) // 처음 보는 서버라 지문 수락이 필요한 장비
  const [reasons, setReasons] = useState<Partial<Record<number, string>>>({}) // 연결 안 된 장비의 이유(측정 시작 칸의 줄에 보인다)
  const [openDevice, setOpenDevice] = useState<{ id: number; n: number; fresh?: boolean } | null>(null) // 새 측정 칸의 설정 단추가 연 장비
  const [connected, setConnected] = useState<{ id: number; seq: number } | null>(null) // 시작 칸에서 연결이 확인된 장비. 맵이 바로 반영한다
  const [modelSheet, setModelSheet] = useState(false) // 새 측정 칸에서 연 모델 등록 칸
  const [pickModel, setPickModel] = useState<{ id: number; n: number } | null>(null) // 방금 등록한 모델을 측정 칸이 고른다
  const [checkSignal, setCheckSignal] = useState(0) // 측정 시작 칸을 열 때마다 바뀌어, 맵이 키 장비를 잠깐 확인하게 한다
  const openStart = () => {
    setOpenedAt(Date.now())
    setStartOpen(true)
    setCheckSignal((value) => value + 1)
  }
  // 주소로 채우는 새 측정(?new=1): 새 측정 칸을 열어 값을 채우고, 주소에서 값을 지운다(새로고침과 뒤로 가기로 다시 열리지 않게).
  // 시작은 하지 않는다.
  const [pendingPrefill, setPendingPrefill] = useState<StartPrefill | null>(null)
  useEffect(() => {
    if (prefill === undefined) {
      return
    }
    const timer = window.setTimeout(() => {
      setPendingPrefill(prefill)
      setOpenedAt(Date.now())
      setStartOpen(true)
      setCheckSignal((value) => value + 1)
      window.history.replaceState(null, '', routeHref({ name: 'project', id, tab }))
    }, 0)
    return () => window.clearTimeout(timer)
  }, [prefill, id, tab])
  // 고른 장비는 맵과 측정 칸이 함께 쓴다. 기본은 모두 고른 것이므로 고르지 않은 장비만 기억한다.
  const [touched, setTouched] = useState<Touched>({}) // 사용자가 고르거나 뺀 장비
  const [pcChosen, setPcChosen] = useState(true) // 아직 등록하지 않은 이 PC를 고른 채인가
  const [error, setError] = useState<string | null>(null)
  const [loaded, setLoaded] = useState(false)
  const [version, setVersion] = useState(0)
  // 다시 읽을 때 접속 정보가 바뀐 장비만 연결 상태를 지운다. ids는 장비 번호, n은 신호 번호다.
  const [resetSignal, setResetSignal] = useState<{ ids: number[]; n: number }>({ ids: [], n: 0 })
  const devicesRef = useRef<Device[]>([])
  const modelsRef = useRef<LlmModel[]>([])
  const linksRef = useRef<DeviceLink[]>([])
  const versionRef = useRef(version)
  const chosenIds = chosenIdsOf(devices, touched)
  const setChosenIds = (ids: number[]) => setTouched((current) => touchedAfterChange(devices, chosenIds, ids, current))
  const reload = () => setVersion((value) => value + 1)
  // 다시 측정: 주소의 ?again=가 있으면 그 측정의 조건을 읽어 새 측정 칸을 채워 연다. 없는 측정이면 빈 칸을 연다.
  const [againPlan, setAgainPlan] = useState<{ id: number; plan: AgainPlan | null } | null>(null)
  useEffect(() => {
    if (again === undefined || !loaded) {
      return
    }
    let cancelled = false
    const openSheet = () => {
      setOpenedAt(Date.now())
      setStartOpen(true)
    }
    api
      .getRun(again)
      .then((run) => {
        if (cancelled) {
          return
        }
        const plan = run.project_id === id ? againPlanOf(run, devicesRef.current, modelsRef.current) : null
        if (plan !== null) {
          setTouched((current) =>
            touchedAfterChange(devicesRef.current, chosenIdsOf(devicesRef.current, current), plan.deviceIds, current),
          )
        }
        setAgainPlan({ id: again, plan })
        openSheet()
      })
      .catch(() => {
        if (!cancelled) {
          setAgainPlan({ id: again, plan: null })
          openSheet()
        }
      })
    return () => {
      cancelled = true
    }
  }, [again, id, loaded])
  // 최근 조건: 이 프로젝트의 끝난 측정에서 서로 다른 조건을 최근 순서로 5개까지 모은다. 측정 칸을 열 때마다 다시 모은다.
  const [recent, setRecent] = useState<RecentEntry[]>([])
  useEffect(() => {
    if (!startOpen || !loaded) {
      return
    }
    let cancelled = false
    api
      .listRuns(id)
      .then((runs) =>
        Promise.all(runs.filter((run) => run.status !== 'running').slice(0, 30).map((run) => api.getRun(run.id).catch(() => null))),
      )
      .then((infos) => {
        if (cancelled) {
          return
        }
        const seen = new Set<string>()
        const entries: RecentEntry[] = []
        for (const info of infos) {
          if (info === null || entries.length >= 5) {
            continue
          }
          const plan = againPlanOf(info, devicesRef.current, modelsRef.current)
          const key = conditionKey(plan)
          if (!seen.has(key)) {
            seen.add(key)
            entries.push({ key, label: conditionLabel(plan), plan })
          }
        }
        setRecent(entries)
      })
      .catch(() => {
        if (!cancelled) {
          setRecent([])
        }
      })
    return () => {
      cancelled = true
    }
  }, [startOpen, loaded, id])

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

  if (!loaded) {
    return <Skeleton lines={5} />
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
  const group = groupOf(tab)
  // 장비 탭 안의 보기: 주소가 ?tab=devices이면 목록, 그 밖이면 맵
  const view: 'map' | 'list' = tab === 'devices' ? 'list' : 'map'

  return (
    <>
      <Crumbs items={[{ label: '프로젝트 목록', href: routeHref({ name: 'home' }) }, { label: project.name }]} />
      <div className="page-head">
        <div className="page-title">
          <h1>{project.name}</h1>
        </div>
      </div>
      <ErrorText message={error} />

      <Tabs<Group>
        label="프로젝트 화면"
        value={group}
        onChange={(next) => goTab(next === 'devices' ? (view === 'list' ? 'devices' : 'map') : next)}
        tabs={[
          { id: 'devices', label: '장비', count: devices.length },
          { id: 'runs', label: '측정' },
          { id: 'llm', label: 'LLM 모델', count: models.length },
        ]}
      />

      <div role="tabpanel" id="panel-devices" aria-labelledby="tab-devices" hidden={group !== 'devices'} className="tab-panel">
        <MapView
          key={id}
          projectId={id}
          devices={devices}
          links={links}
          chosenIds={chosenIds}
          onChosenChange={setChosenIds}
          onChanged={reload}
          active={group === 'devices'}
          view={view}
          onViewChange={(next) => goTab(next === 'list' ? 'devices' : 'map')}
          resetSignal={resetSignal}
          onOpenStart={openStart}
          openDevice={openDevice}
          onStatusChange={(next, reasons, fingerprints) => {
            setStatuses(next)
            setReasons(reasons)
            setFingerprintIds(fingerprints)
          }}
          pcChosen={pcChosen}
          checkSignal={checkSignal}
          connected={connected}
        />
      </div>

      <div role="tabpanel" id="panel-runs" aria-labelledby="tab-runs" hidden={group !== 'runs'} className="tab-panel">
        <RunList projectId={id} onNew={openStart} />
      </div>

      <div role="tabpanel" id="panel-llm" aria-labelledby="tab-llm" hidden={group !== 'llm'} className="tab-panel">
        <LlmModelSection projectId={id} models={models} onChanged={reload} active={group === 'llm'} />
      </div>

      <StartSheet
        projectId={id}
        prefill={pendingPrefill}
        devices={devices}
        models={models}
        chosenIds={chosenIds}
        onChosenChange={setChosenIds}
        pcPending={pcPendingOf(devices)}
        pcChosen={pcChosen}
        onPcChosenChange={setPcChosen}
        onDevicesChanged={reload}
        statuses={statuses}
        reasons={reasons}
        fingerprintIds={fingerprintIds}
        onConnected={(deviceId) => setConnected((prev) => ({ id: deviceId, seq: (prev?.seq ?? 0) + 1 }))}
        onRegisterModel={() => {
          // 새 측정 칸을 닫고 모델 등록 칸을 연다. 등록하거나 닫으면 측정 칸으로 돌아온다(값은 그대로)
          setStartOpen(false)
          setModelSheet(true)
        }}
        pickModel={pickModel}
        onAddDevice={(kind) => {
          // 새 측정 칸에서 장비를 만든다. 고른 상태로 두고, 그 장비의 설정 칸을 열며, 닫으면 여기로 돌아온다
          const base = { windows: 'Windows', linux: 'Linux', mac: 'Mac', vm: 'VM' } as const
          const name = nextName(base[kind], devices.map((device) => device.name))
          const body = kind === 'windows' ? { kind: 'windows_remote' as const } : kind === 'mac' ? { kind: 'mac' as const } : { kind: 'linux' as const, is_vm: kind === 'vm' }
          api
            .createDevice(id, { name, ...body })
            .then((created) => {
              setTouched((current) => ({ ...current, [created.id]: true }))
              reload()
              setOpenDevice((current) => ({ id: created.id, n: (current?.n ?? 0) + 1, fresh: true }))
              goTab('devices')
            })
            .catch((caught: unknown) => setError(messageOf(caught)))
        }}
        onOpenDevice={(deviceId) => {
          setOpenDevice((current) => ({ id: deviceId, n: (current?.n ?? 0) + 1 }))
          goTab('devices') // 장비 설정 칸은 장비 탭 안에 있으므로 그 탭으로 옮긴다(새 측정 칸은 그대로 둔다)
        }}
        open={startOpen}
        openedAt={openedAt}
        onClose={() => {
          setStartOpen(false)
          if (again !== undefined) {
            window.location.hash = routeHref({ name: 'project', id, tab }) // 칸을 닫으면 ?again=를 뗀다
          }
        }}
        resetKey={group + view}
        again={againPlan !== null && againPlan.id === again ? againPlan.plan : null}
        recent={recent}
      />
      {modelSheet && (
        <LlmModelSheet
          projectId={id}
          existingNames={models.map((item) => item.name)}
          onClose={() => {
            setModelSheet(false)
            setStartOpen(true)
          }}
          onCreated={(created) => {
            setModelSheet(false)
            reload()
            setPickModel((current) => ({ id: created.id, n: (current?.n ?? 0) + 1 }))
            setStartOpen(true)
          }}
        />
      )}
    </>
  )
}
