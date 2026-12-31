// 측정 시작 옆 칸(28단계 파트 B). 맵과 측정 탭이 같은 것을 연다. 예전의 RunStartForm과 MapStart를 합쳤다.
// 동작은 그대로다: 연결 못 한 장비 안내(24단계), 지문 수락은 누를 때만, 수락해도 시작하지 않음,
// 비밀번호와 키와 변수 값은 시작에 성공하면 지우고 실패하면 남긴다. 칸을 고치면 안내를 지운다.
import { useCallback, useEffect, useId, useRef, useState, type FormEvent } from 'react'
import { hostKeyInfo } from './useDeviceCheck'
import { api, ApiError, type Device, type LlmJobBody, type LoadJobBody, type LlmModel, type LoadTools, type RunCreate } from '../api'
import { isConnectionError, messageOf } from '../errors'
import { buildJobBody, changeModels, estimateBody, estimateText, pruneForm, jobProblems, plannedRequests, type JobForm } from '../llm'
import { routeHref } from '../route'
import { buildRunBody, passwordDevices, runProblems, type RunFormValues } from '../runRequest'
import { deviceReasonText, sameNoticeContext, type NoticeContext } from '../checkRules'
import { notStartedOf, type NotStarted, type NotStartedDevice } from '../startCheck'
import {
  addressSummaryLine,
  applyTimeChoice,
  CUSTOM_TIME,
  DEFAULT_TIME_CHOICE,
  clearFieldError,
  fieldOfError,
  firstFieldOf,
  inAdvanced,
  loadStartPrefs,
  saveStartPrefs,
  sendsDuration,
  START_KINDS,
  summaryLine,
  TIME_OPTIONS,
  TIME_PRESETS,
  timeModeOf,
  type FieldErrors,
  type FieldKey,
  type StartKind,
} from '../startForm'
import { STATUS_LABEL, hostText, kindText, mapKindOf, needsSetup, type MapStatus } from '../map'
import { onlyPcOrNone, startCountOf } from '../chosen'
import { isSeries, parseUsers, restOf, seriesSummary } from '../seriesRun'
import { IDLE_AFTER_LABEL, IDLE_BEFORE_LABEL, idleSum } from '../idle'
import { autoRunName, jobFormOf, loadFormOf, timeChoiceFor, type AgainPlan, type RecentEntry } from '../again'
import {
  applyPrefs,
  buildLoadBody,
  changeTool,
  clearValues,
  currentPaths,
  EMPTY_LOAD_FORM,
  isSimple,
  loadPrefs,
  readyToolOf,
  savePrefs,
  toolProblem,
  TOOL_DOWNLOAD_ID,
  RECENT_SCENARIOS_KEY,
  readRecentScenarios,
  rememberScenario,
  trimPath,
  loadProblems,
  type LoadForm,
  toolReady,
  applyLoadPrefill,
} from '../load'
import { Alert, Field, Icon, Menu, Segmented, Sheet, StateDot, Tip, type IconName } from './ui'
import { iconNameOf } from './kindIcons'
import { LlmAdvancedFields, LlmJobPart } from './LlmJobPart'
import { LoadJobPart } from './LoadJobPart'
import { needsPassword } from './useDeviceCheck'
import { shortcutStarts, waitUntilFree } from '../runWait'
import type { StartPrefill } from '../route'

// 부하 도구 선택지의 이름 옆 준비 상태. 칸과 같은 판정(toolReady)을 쓴다. 목록을 아직 못 받았으면 이름만 쓴다.
function toolChoiceLabel(
  tool: 'k6' | 'jmeter',
  name: string,
  load: LoadForm,
  tools: LoadTools | null,
  verified: { tool: 'k6' | 'jmeter'; path: string } | null,
): string {
  if (tools === null) {
    return name
  }
  const ready = toolReady(load.paths[tool].toolPath, tools.items[tool].path, verified?.tool === tool ? verified.path : null)
  return ready ? `${name} · 준비됨` : `${name} · 받기 필요`
}

// 저장소를 쓸 수 없으면(브라우저 설정 등) 저장하지 않는다.
function browserStore() {
  try {
    return window.localStorage
  } catch {
    return undefined
  }
}

const EMPTY_JOB: JobForm = {
  modelIds: [],
  prompts: [''],
  repeat: '1',
  maxTokens: '',
  temperature: '',
  timeoutSec: '300',
  allowExternal: false,
  apiKeys: {},
}

const KIND_ICON: Record<StartKind, IconName> = { none: 'pc', load: 'load', llm: 'chat' }

// 연결 상태 점의 색. 색만으로 알리지 않는다: 글자는 STATUS_LABEL이 쓴다.
function toneOf(status: MapStatus): 'ok' | 'bad' | 'warn' | 'busy' | undefined {
  if (status === 'connected') {
    return 'ok'
  }
  if (status === 'not_connected') {
    return 'bad'
  }
  if (status === 'needs_setup') {
    return 'warn'
  }
  if (status === 'checking') {
    return 'busy'
  }
  return undefined
}

// 24단계 안내: 시작하지 못한 시점의 칸 값. 칸이 바뀌면 안내를 지운다.
type NoticeState = NotStarted & NoticeContext

// 처음 보는 서버의 지문을 그 줄에서 수락한다. 지문을 받아 보여 주고, 사용자가 "지문이 같습니다"를 누를 때만 수락한다.
// 지문이 바뀐 서버는 수락하지 않는다(장비 설정 칸에서 확인한다).
function FingerprintLine({
  device,
  password,
  known,
  onAccepted,
}: {
  device: Device
  password?: string // 비밀번호 장비면 그 칸의 값. 수락할 때 함께 보낸다(저장하지 않는다)
  known?: string // 이미 받은 지문. 있으면 다시 묻지 않는다
  onAccepted: () => void
}) {
  const [fingerprint, setFingerprint] = useState<string | null>(known ?? null)
  const [message, setMessage] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    if (known !== undefined) {
      return
    }
    let cancelled = false
    api.checkDevice(device.id, {}).then(
      () => undefined,
      (caught: unknown) => {
        if (cancelled) {
          return
        }
        const info = caught instanceof ApiError ? hostKeyInfo(caught) : null
        if (info?.code === 'unknown_host_key' && info.fingerprint) {
          setFingerprint(info.fingerprint)
        } else if (info?.code === 'changed_host_key') {
          setMessage('저장된 서버 키와 다릅니다. 장비 설정에서 확인하세요.')
        } else {
          setMessage(messageOf(caught))
        }
      },
    )
    return () => {
      cancelled = true
    }
  }, [device.id, known])
  if (message !== null) {
    return <span role="status">{message}</span>
  }
  if (fingerprint === null) {
    return null
  }
  return (
    <span className="fingerprint-line">
      <span>처음 접속하는 서버입니다. 지문: {fingerprint}</span>
      <button
        type="button"
        disabled={busy}
        onClick={() => {
          setBusy(true)
          api
            .checkDevice(device.id, { accept_host_key: fingerprint, ...(password ? { password } : {}) })
            .then(() => onAccepted())
            .catch((caught: unknown) => setMessage(messageOf(caught)))
            .finally(() => setBusy(false))
        }}
      >
        지문이 같습니다
      </button>
    </span>
  )
}

export function StartSheet({
  projectId,
  devices,
  models,
  chosenIds,
  onChosenChange,
  pcPending,
  pcChosen,
  onPcChosenChange,
  onDevicesChanged,
  statuses,
  reasons = {},
  onOpenDevice,
  fingerprintIds = [],
  onConnected,
  onAddDevice,
  onRegisterModel,
  pickModel = null,
  prefill = null,
  open,
  openedAt,
  onClose,
  resetKey,
  again = null,
  recent = [],
}: {
  projectId: number
  devices: Device[]
  models: LlmModel[]
  chosenIds: number[]
  onChosenChange: (ids: number[]) => void
  pcPending: boolean // 이 PC가 아직 등록되지 않았다. 첫 줄에 이 PC를 보인다
  pcChosen: boolean // 등록되지 않은 이 PC를 고른 채인가(기본은 고른 채다)
  onPcChosenChange: (on: boolean) => void
  onDevicesChanged: () => void // 여기서 이 PC를 넣은 뒤 장비를 다시 읽게 한다
  statuses: Partial<Record<number, MapStatus>> // 맵이 알려 준 연결 상태(점과 글자)
  reasons?: Partial<Record<number, string>> // 연결 안 된 장비의 이유 한 줄
  onOpenDevice?: (id: number) => void // 설정 단추: 장비 설정 칸을 이 칸 위에 연다(닫으면 여기로 돌아온다)
  fingerprintIds?: number[] // 처음 보는 서버라 지문을 수락해야 하는 장비
  onConnected?: (deviceId: number) => void // 지문 수락이나 비밀번호 확인에 성공하면 맵에도 알린다
  onAddDevice?: (kind: 'windows' | 'linux' | 'mac' | 'vm') => void // 장비 추가: 만들고 그 장비의 설정 칸을 연다
  onRegisterModel?: () => void // 모델 등록: 모델 등록 칸을 열고, 등록하면 이 칸으로 돌아온다
  pickModel?: { id: number; n: number } | null // 방금 등록한 모델. 고른 채로 둔다
  prefill?: StartPrefill | null // 주소로 채울 값(?new=1). 채우기만 하고 시작하지 않는다
  open: boolean
  openedAt: number // 칸을 연 시각(누른 때 정한다). 이름을 채우는 데 쓴다
  onClose: () => void
  resetKey: string // 화면 탭이 바뀌면 바뀐다. 바뀌면 비밀번호와 키를 지운다.
  again?: AgainPlan | null // 다시 측정: 채울 조건. null이면 빈 칸이다
  recent?: RecentEntry[] // 최근 조건(이 프로젝트의 끝난 측정, 최근 순서)
}) {
  const store = browserStore()
  const groupName = useId()
  const [kind, setKind] = useState<'none' | 'llm' | 'load'>('none')
  const [job, setJob] = useState<JobForm>(EMPTY_JOB)
  // 모델 등록 칸에서 막 만든 모델을 고른 채 돌아온다(값은 그대로 남는다)
  useEffect(() => {
    if (pickModel === null) {
      return
    }
    const timer = window.setTimeout(() => {
      setJob((current) =>
        current.modelIds.includes(pickModel.id) ? current : changeModels(current, [...current.modelIds, pickModel.id]),
      )
    }, 0)
    return () => window.clearTimeout(timer)
  }, [pickModel])
  const [load, setLoad] = useState<LoadForm>(() => applyPrefs(EMPTY_LOAD_FORM, loadPrefs(store)))
  const [loadTools, setLoadTools] = useState<LoadTools | null>(null)
  const [verifiedTool, setVerifiedTool] = useState<{ tool: 'k6' | 'jmeter'; path: string } | null>(null) // 적은 도구 경로가 서버에서 확인된 것
  // 처음 쓰는 사람(저장된 값이 없음)은 이 PC에 준비된 도구를 고른다. 직접 고른 뒤에는 건드리지 않는다.
  const [firstUse] = useState(() => loadPrefs(store) === null)
  const toolPicked = useRef(false)
  function onToolsLoaded(tools: LoadTools) {
    setLoadTools(tools)
    if (firstUse && !toolPicked.current) {
      setLoad((current) => changeTool(current, readyToolOf(tools)))
    }
  }
  useEffect(() => {
    savePrefs(store, load)
  }, [store, load])
  const view = pruneForm(job, models)
  // 예상 시간: 고른 모델, 질문 수, 반복이 바뀔 때만 다시 묻는다. 지난 값이 없으면 시간을 보이지 않는다.
  const estimateInput = kind === 'llm' ? estimateBody(view, models) : null
  const estimateKey = estimateInput === null ? null : JSON.stringify(estimateInput)
  const [estimate, setEstimate] = useState<{ key: string; seconds: number | null } | null>(null)
  useEffect(() => {
    if (estimateKey === null) {
      return
    }
    let cancelled = false
    api.estimateLlm(projectId, JSON.parse(estimateKey)).then(
      (result) => {
        if (!cancelled) {
          setEstimate({ key: estimateKey, seconds: result.seconds })
        }
      },
      () => {
        if (!cancelled) {
          setEstimate({ key: estimateKey, seconds: null })
        }
      },
    )
    return () => {
      cancelled = true
    }
  }, [estimateKey, projectId])
  const shownSeconds = estimate !== null && estimate.key === estimateKey ? estimate.seconds : null
  // 등록된 모델이 하나뿐이면 처음부터 고른다. 사용자가 뺀 뒤에는 다시 고르지 않는다.
  const autoPicked = useRef(false)
  useEffect(() => {
    if (autoPicked.current || models.length !== 1) {
      return
    }
    const onlyId = models[0].id
    const timer = window.setTimeout(() => {
      autoPicked.current = true
      setJob((current) => (current.modelIds.length === 0 ? changeModels(current, [onlyId]) : current))
    }, 0)
    return () => window.clearTimeout(timer)
  }, [models])
  const [name, setName] = useState('')
  const [nameEdited, setNameEdited] = useState(false)
  const [startPrefs] = useState(() => loadStartPrefs(store)) // 마지막에 시작한 시간과 간격(사이클 5)
  const [timed, setTimed] = useState(startPrefs?.timed ?? false)
  const [timeChoice, setTimeChoice] = useState(startPrefs?.time ?? DEFAULT_TIME_CHOICE)
  const [minutes, setMinutes] = useState(startPrefs?.minutes ?? '5')
  const [seconds, setSeconds] = useState(startPrefs?.seconds ?? '0')
  const [intervalText, setIntervalText] = useState(startPrefs?.intervalText ?? '1')
  const [idleBeforeText, setIdleBeforeText] = useState('0') // 작업 전 유휴(초). 빈 칸은 0이다
  const [idleAfterText, setIdleAfterText] = useState('0') // 작업 종료 뒤 유휴(초)
  const chooseTime = (choice: string) => {
    setTimeChoice(choice)
    const next = applyTimeChoice(choice, minutes, seconds)
    setMinutes(next.minutes)
    setSeconds(next.seconds)
  }
  // 주소로 채우기: 이전에 쓰던 값이 아니라 기본값에서 시작한다. 주소가 없거나 틀린 칸은 비운다. 시작은 하지 않는다.
  useEffect(() => {
    if (prefill === null) {
      return
    }
    const timer = window.setTimeout(() => {
      setKind(prefill.kind)
      // 경로와 변수는 그대로 둔다. 시험 시간은 부하 주소 방식에서만 칸으로 채운다
      const loadValues = { url: prefill.url, users: prefill.users, seconds: prefill.kind === 'load' ? prefill.seconds : undefined }
      setLoad((current) => applyLoadPrefill(current, loadValues))
      // 시간 지정: 초 값이 있으면 시간 지정으로 채운다. 시나리오 주소 방식은 시험 시간 칸을 쓴다.
      const timedSeconds = prefill.kind === 'load' || prefill.seconds === undefined ? undefined : prefill.seconds
      if (timedSeconds === undefined || timedSeconds === null) {
        setTimed(false)
        setTimeChoice(DEFAULT_TIME_CHOICE)
        setMinutes('5')
        setSeconds('0')
      } else {
        const minutesPart = String(Math.floor(timedSeconds / 60))
        const secondsPart = String(timedSeconds % 60)
        setTimed(true)
        setTimeChoice(timeChoiceFor(minutesPart, secondsPart))
        setMinutes(minutesPart)
        setSeconds(secondsPart)
      }
    }, 0)
    return () => window.clearTimeout(timer)
  }, [prefill])
  const [passwords, setPasswords] = useState<Record<number, string>>({})
  // 비밀번호 장비의 줄 확인 결과. 칸을 벗어날 때 한 번 확인하고, 닫으면 지운다(비밀번호는 저장하지 않는다).
  const [rowChecks, setRowChecks] = useState<Record<number, { state: 'checking' | 'ok' | 'failed'; reason?: string; fingerprint?: string }>>({})
  const [busy, setBusy] = useState(false)
  const startingRef = useRef(false) // 시작 중이면 다시 시작하지 않는다(두 번 시작 금지)
  const cancelWaitRef = useRef(false) // 앞 측정을 기다리는 중에 취소했다
  const [waitingFinish, setWaitingFinish] = useState(false) // 앞 측정을 마무리하는 중이라 기다리고 있다
  const [topError, setTopError] = useState<string | null>(null)
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({})
  const [activeId, setActiveId] = useState<number | null>(null)
  const [notStarted, setNotStarted] = useState<NoticeState | null>(null)
  const [advancedOpen, setAdvancedOpen] = useState(false)
  const [advancedSlot, setAdvancedSlot] = useState<HTMLElement | null>(null) // 부하 칸이 고급 설정에 넣을 자리
  // 발 바로 위의 알림이 생기면 보이는 곳으로 옮긴다(긴 양식에서 단추를 눌러도 이유를 놓치지 않게)
  const showAlert = useCallback((element: HTMLDivElement | null) => element?.scrollIntoView({ block: 'nearest' }), [])
  const [seen, setSeen] = useState({ open, resetKey, openedAt })
  const [appliedAgain, setAppliedAgain] = useState<AgainPlan | null>(null)
  const [droppedNotice, setDroppedNotice] = useState<string[]>([]) // 다시 측정에서 지워진 장비와 모델 이름
  const [picked, setPicked] = useState<AgainPlan | null>(null) // 최근 조건에서 고른 조건(복사본)
  const [pickedKey, setPickedKey] = useState('')

  // 닫거나 탭이 바뀌면 비밀번호와 API 키를 지운다. 나머지 값은 남는다. 열 때 이름을 채운다(고치지 않았을 때만).
  // 보이는 상태가 바뀔 때 화면을 그리면서 맞춘다(효과로 상태를 바꾸지 않는다).
  if (seen.open !== open || seen.resetKey !== resetKey || seen.openedAt !== openedAt) {
    setSeen({ open, resetKey, openedAt })
    if (!open || seen.resetKey !== resetKey) {
      setDroppedNotice([])
      setRowChecks({})
      setPicked(null)
      setPickedKey('')
      setPasswords({})
      setJob((current) => (Object.keys(current.apiKeys).length === 0 ? current : { ...current, apiKeys: {} }))
    }
  }


  // 다시 측정(또는 고른 최근 조건)의 조건을 채운다. 원본이 바뀔 때 한 번만 채운다(그리면서 맞춘다). 비밀번호와 키는 채우지 않는다.
  const source = picked ?? again
  if (source !== appliedAgain) {
    setAppliedAgain(source)
    if (source !== null) {
      setKind(source.kind)
      if (source.load !== null) {
        const load = source.load
        setLoad((current) => loadFormOf(current, load))
      }
      if (source.llm !== null) {
        const llm = source.llm
        setJob((current) => jobFormOf(current, llm))
      }
      setTimed(source.timed)
      setTimeChoice(timeChoiceFor(source.minutes, source.seconds))
      if (source.minutes !== null && source.seconds !== null) {
        setMinutes(source.minutes)
        setSeconds(source.seconds)
      }
      setIntervalText(source.intervalText)
      setIdleBeforeText(String(source.idleBefore))
      setIdleAfterText(String(source.idleAfter))
      setDroppedNotice(source.dropped)
      setFieldErrors({})
      setTopError(null)
    }
  }

  const selected = devices.filter((device) => chosenIds.includes(device.id))
  const pcNames = pcPending && pcChosen ? ['이 PC'] : []
  const autoName = autoRunName(
    {
      kind,
      deviceNames: [...pcNames, ...selected.map((device) => device.name)],
      load: kind === 'load' ? load : null,
      modelCount: view.modelIds.length,
      timed,
      minutes,
      seconds,
    },
    new Date(openedAt),
  )
  const nameShown = nameEdited ? name : autoName
  const tileValue: StartKind = kind
  // 시나리오 경로와 주소만 넣기 값은 안내가 맞는지 보는 데 쓴다.
  const scriptNow = kind === 'load' ? trimPath(currentPaths(load).scriptPath) : ''
  const simpleNow = kind === 'load' ? JSON.stringify([load.useFile, load.simple]) : ''
  const nowContext: NoticeContext = {
    job: kind,
    chosen: chosenIds.join(','),
    script: scriptNow,
    simple: simpleNow,
    passwords,
  }
  // 칸의 값이 바뀌면 안내를 지운다. 되돌려도 다시 나오지 않는다.
  if (notStarted !== null && !sameNoticeContext(notStarted, nowContext)) {
    setNotStarted(null)
  }
  const notice = notStarted !== null && sameNoticeContext(notStarted, nowContext) ? notStarted : null

  // 비밀번호 장비의 줄을 확인한다. 비밀번호를 치고 칸을 벗어날 때 한 번 확인하고, 확인 중에도 시작할 수 있다.
  function checkRow(device: Device) {
    const password = passwords[device.id] ?? ''
    if (password === '') {
      return
    }
    setRowChecks((list) => ({ ...list, [device.id]: { state: 'checking' } }))
    api
      .checkDevice(device.id, { password })
      .then(() => {
        setRowChecks((list) => ({ ...list, [device.id]: { state: 'ok' } }))
        onConnected?.(device.id)
      })
      .catch((caught: unknown) => {
        // 처음 보는 서버면 지문을 보여 주고 수락하게 한다. 수락할 때 이 칸의 비밀번호를 함께 보낸다.
        const info = caught instanceof ApiError ? hostKeyInfo(caught) : null
        if (info?.code === 'unknown_host_key' && info.fingerprint) {
          setRowChecks((list) => ({ ...list, [device.id]: { state: 'failed', reason: '지문을 수락해야 연결할 수 있습니다', fingerprint: info.fingerprint } }))
          return
        }
        setRowChecks((list) => ({ ...list, [device.id]: { state: 'failed', reason: messageOf(caught) } }))
      })
  }

  // 지문을 수락하면 줄과 맵이 바로 연결됨이 된다(다시 확인하라고 하지 않는다)
  function acceptedRow(device: Device) {
    setRowChecks((list) => ({ ...list, [device.id]: { state: 'ok' } }))
    onConnected?.(device.id)
  }

  // 최근 조건을 고르면 다시 측정과 같은 방법으로 칸을 채운다. 복사본을 넘기므로 같은 조건을 다시 골라도 채운다.
  function pickRecent(key: string) {
    const item = recent.find((entry) => entry.key === key)
    setPickedKey(key)
    setPicked(item ? { ...item.plan } : null)
  }

  function chooseKind(value: StartKind) {
    setFieldErrors({}) // 다른 종류의 오류를 남기지 않는다
    setTopError(null)
    setKind(value)
  }

  // 오류가 있는 칸으로 초점을 옮긴다. 접힌 고급 설정 안이면 펼친 뒤에 옮긴다.
  function focusField(key: FieldKey) {
    window.setTimeout(() => {
      const tool = key === 'tool' ? document.getElementById(TOOL_DOWNLOAD_ID) : null
      const box = document.querySelector<HTMLElement>(`#start-form [data-field="${key}"]`)
      const target =
        tool ??
        box?.querySelector<HTMLElement>('[aria-invalid="true"]') ??
        box?.querySelector<HTMLElement>('input, textarea, select') ??
        box?.querySelector<HTMLElement>('button:not(.tip > button)') // 설명 아이콘에 두면 풍선이 칸을 가린다
      target?.focus()
    }, 0)
  }

  // 고른 채로 시작하면 이 PC를 그때 등록한다. 한 번만 등록하고(ref), 등록만 되고 시작에 실패해도 그대로 둔다.
  const pcRegisteredRef = useRef<Device | null>(null)
  // 장비 목록에 이 PC가 나타나면 등록은 끝난 것이다. 그 뒤로 지운 장비 번호를 보내지 않도록 비운다.
  useEffect(() => {
    if (pcRegisteredRef.current !== null && devices.some((device) => device.id === pcRegisteredRef.current?.id)) {
      pcRegisteredRef.current = null
    }
  }, [devices])
  async function registerPc(): Promise<Device | null> {
    if (pcRegisteredRef.current !== null) {
      return pcRegisteredRef.current
    }
    try {
      const created = await api.createDevice(projectId, { name: '이 PC', kind: 'windows' })
      pcRegisteredRef.current = created
      onDevicesChanged()
      return created
    } catch (caught) {
      setTopError(messageOf(caught))
      return null
    }
  }

  // 고칠 것을 모두 칸에 잇는다. 칸을 정할 수 없는 문장은 위쪽 알림에 모은다. 첫 칸(화면 순서)으로 초점을 옮긴다.
  function showProblems(problems: string[]) {
    const errors: FieldErrors = {}
    const loose: string[] = []
    const keys: FieldKey[] = []
    for (const message of problems) {
      const key = fieldOfError(message)
      if (key === null) {
        loose.push(message)
        continue
      }
      keys.push(key)
      if (errors[key] === undefined) {
        errors[key] = message
      }
    }
    setFieldErrors(errors)
    if (loose.length > 0) {
      setTopError(loose.join(' '))
    }
    const first = firstFieldOf(keys)
    if (first !== null) {
      if (inAdvanced(first)) {
        setAdvancedOpen(true)
      }
      focusField(first)
    }
  }

  function fail(message: string) {
    showProblems([message])
  }

  // 측정 시작. allowMissing이면 연결 못 한 장비가 있어도 작업을 시작하라는 뜻이다(사용자가 누른 경우만).
  // 시작 한 번. 앞 측정이 아직 끝나지 않았으면 'busy'를 돌려준다(기다림은 startRun이 한다).
  async function startOnce(allowMissing: boolean): Promise<{ busy: string } | void> {
    setTopError(null)
    setFieldErrors({})
    setActiveId(null)
    setNotStarted(null)
    // 시작 전에 고칠 것을 모두 모은다(종류, 도구, 장비 수, 측정 이름, 간격, 시간)
    const problems: string[] = []
    if (kind === 'llm') {
      problems.push(...jobProblems(view, models))
    }
    if (kind === 'load') {
      const missingTool = toolProblem(load, loadTools)
      if (missingTool !== null) {
        problems.push(missingTool)
      }
      // 도구가 없다는 오류가 있으면 같은 칸의 도구 경로 오류는 한 번만 보인다
      const loadErrors = loadProblems(load)
      problems.push(...(missingTool !== null ? loadErrors.filter((text) => !text.startsWith('도구 경로')) : loadErrors))
    }
    // 유휴는 작업이 있을 때만 쓴다(장비만일 때는 칸이 보이지 않으므로 값을 보내지 않는다)
    const idleForm = kind === 'none' ? {} : { idleBeforeText, idleAfterText }
    const form: RunFormValues = { name: nameShown, intervalText, timed: sendsDuration(timeMode, timed), minutes, seconds, ...idleForm }
    problems.push(...runProblems(form, selected.length + (pcPending && pcChosen ? 1 : 0), kind !== 'none'))
    if (problems.length > 0) {
      showProblems(problems)
      return
    }
    let jobBody: LlmJobBody | LoadJobBody | undefined
    if (kind === 'llm') {
      jobBody = buildJobBody(view, models)
    }
    if (kind === 'load') {
      jobBody = buildLoadBody(load)
    }
    let pc: Device | null = null
    if (pcPending && pcChosen) {
      pc = await registerPc()
      if (pc === null) {
        return
      }
    }
    const built = buildRunBody(form, pc === null ? selected : [...selected, pc], passwords, jobBody)
    if (!built.ok) {
      fail(built.error)
      return
    }
    const body: RunCreate = built.body
    if (allowMissing) {
      body.allow_missing_devices = true
    }
    const snapshot: NoticeContext = { job: kind, chosen: chosenIds.join(','), script: scriptNow, simple: simpleNow, passwords }
    setBusy(true)
    try {
      // 접속자 수가 여러 개면 차례로 잰다. 첫 측정 번호로 옮긴다.
      const series = kind === 'load' && isSimple(load) ? parseUsers(load.simple.users) : null
      const runId =
        series !== null && series.ok && isSeries(series.users)
          ? (await api.startSeries(projectId, { ...body, users: series.users, rest_sec: restOf(load.simple.rest) ?? 0 })).run_ids[0]
          : (await api.createRun(projectId, body)).id
      saveStartPrefs(store, { timed, time: timeChoice, minutes, seconds, intervalText })
      // 시작에 성공한 시나리오 경로만 도구마다 최근 목록에 남긴다(이 브라우저에만)
      if (kind === 'load' && !isSimple(load) && store !== undefined) {
        try {
          const recent = rememberScenario(readRecentScenarios(store.getItem(RECENT_SCENARIOS_KEY)), load.tool, currentPaths(load).scriptPath)
          store.setItem(RECENT_SCENARIOS_KEY, JSON.stringify(recent))
        } catch {
          // 저장이 안 되어도 측정은 이미 시작되었다
        }
      }
      // 시작에 성공했을 때만 변수 값, 비밀번호, API 키를 비운다. 실패하면 모두 남는다.
      setLoad((current) => clearValues(current))
      setPasswords({})
      setJob((current) => ({ ...current, apiKeys: {} }))
      onClose()
      window.location.hash = routeHref({ name: 'run', id: runId })
    } catch (caught) {
      const missing = notStartedOf(caught)
      if (missing !== null) {
        setNotStarted({ ...missing, ...snapshot })
      } else if (caught instanceof ApiError && caught.status === 409 && caught.message.includes('진행 중')) {
        return { busy: caught.message } // 앞 측정을 마무리하는 중일 수 있다: 기다렸다가 다시 시작한다
      } else if (caught instanceof ApiError && caught.status === 409) {
        setTopError(caught.message)
      } else {
        setTopError(messageOf(caught)) // 끊겼을 때의 위쪽 안내는 이 칸에 가려지므로 여기에도 보인다
      }
    } finally {
      setBusy(false)
    }
  }

  // 시작을 누르면 한 번만 시작한다. 앞 측정이 끝나지 않았으면 최대 10초 기다렸다가 이어서 시작한다(취소 가능).
  async function startRun(allowMissing: boolean) {
    if (startingRef.current) {
      return
    }
    startingRef.current = true
    try {
      const outcome = await startOnce(allowMissing)
      if (outcome === undefined) {
        return
      }
      cancelWaitRef.current = false
      setWaitingFinish(true)
      const result = await waitUntilFree(() => api.activeRun().then((active) => active !== null), {
        limitMs: 10_000,
        intervalMs: 500,
        cancelled: () => cancelWaitRef.current,
        sleep: (ms) => new Promise((resolve) => window.setTimeout(resolve, ms)),
        now: () => Date.now(),
      })
      setWaitingFinish(false)
      if (result === 'free') {
        const again = await startOnce(allowMissing)
        if (again !== undefined) {
          setTopError(again.busy)
        }
      } else if (result === 'timeout') {
        setTopError(outcome.busy)
        const active = await api.activeRun().catch(() => null)
        setActiveId(active ? active.id : null)
      }
    } finally {
      startingRef.current = false
    }
  }

  const chosenCount = startCountOf(selected.map((device) => device.id), pcPending, pcChosen)
  // 시간을 묻는 방식은 종류와 부하의 주소 방식에 따른다(사이클 4). 주소 방식은 시험 시간을 측정 시간으로 쓴다.
  const jmeterAddress = kind === 'load' && isSimple(load) // 주소 방식이면 시험 시간이 곧 측정 시간이다(k6, JMeter 공통)
  const timeMode = timeModeOf(kind, jmeterAddress)
  const timeOptions = timeMode === 'hidden' ? null : TIME_OPTIONS[timeMode]
  const parsedUsers = kind === 'load' && isSimple(load) ? parseUsers(load.simple.users) : null
  const multi = parsedUsers !== null && parsedUsers.ok && isSeries(parsedUsers.users)
  // Ctrl+Enter(Mac은 ⌘+Enter)로 시작한다. 새 측정 칸이 열려 있을 때만. 한글 조합 중이면 무시한다.
  // 시작 중이거나 앞 측정을 기다리는 중이면 다시 시작하지 않는다. 안쪽 대화 상자(장비 추가, 모델 등록)가 열려 있으면 시작하지 않는다.
  const latestStart = useRef<(allowMissing: boolean) => void>(() => undefined)
  useEffect(() => {
    latestStart.current = (allowMissing) => void startRun(allowMissing)
  })
  useEffect(() => {
    if (!open) {
      return
    }
    function onKey(event: KeyboardEvent) {
      const starts = shortcutStarts({
        key: event.key,
        ctrlOrMeta: event.ctrlKey || event.metaKey,
        isComposing: event.isComposing,
        busy,
        waiting: waitingFinish,
        starting: startingRef.current,
        openDialogs: document.querySelectorAll('dialog[open]').length,
      })
      if (!starts) {
        return
      }
      event.preventDefault()
      latestStart.current(false)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, busy, waitingFinish])

  const summary =
    timeMode === 'hidden' && multi && parsedUsers !== null && parsedUsers.ok
      ? `장비 ${chosenCount}대 · ${seriesSummary(parsedUsers.users, Number(load.simple.seconds) || 0, restOf(load.simple.rest) ?? 0, idleSum(idleBeforeText, idleAfterText))}`
      : timeMode === 'hidden'
        ? addressSummaryLine(chosenCount, Number(load.simple.users) || 0, Number(load.simple.seconds) || 0)
        : summaryLine(chosenCount, timed, minutes, seconds, timeOptions?.direct)

  return (
    <>
      {open && (
        <Sheet
          title="새 측정"
          onClose={onClose}
          wide
          helpTopic="measure"
          footer={
            <>
              <span className="summary">
                {summary}
                {kind === 'llm' && (plannedRequests(view, models) ?? 0) > 0 && ` · 요청 ${plannedRequests(view, models)}개`}
                {kind === 'llm' && shownSeconds !== null && ` · ${estimateText(shownSeconds)}`}
              </span>
              <button type="button" onClick={onClose}>
                취소
              </button>
              <button type="submit" form="start-form" className="primary" disabled={busy}>
                {busy ? '연결 중…' : '측정 시작'}
              </button>
            </>
          }
        >
          <form
            id="start-form"
            className="panel-form"
            noValidate
            onChange={(event) => {
              // 고친 칸의 오류는 바로 지운다
              const key = (event.target as HTMLElement).closest<HTMLElement>('[data-field]')?.dataset.field as FieldKey | undefined
              if (key !== undefined && fieldErrors[key] !== undefined) {
                setFieldErrors((current) => clearFieldError(current, key))
              }
            }}
            onSubmit={(event: FormEvent) => {
              event.preventDefault()
              void startRun(false)
            }}
          >
            {recent.length > 0 && (
              <Field label="최근 조건" name="recent" error={null}>
                {(control) => (
                  <select {...control} value={pickedKey} onChange={(event) => pickRecent(event.target.value)}>
                    <option value="">고르세요</option>
                    {recent.map((item) => (
                      <option key={item.key} value={item.key}>
                        {item.label}
                      </option>
                    ))}
                  </select>
                )}
              </Field>
            )}
            <fieldset className="group">
              <legend className="sr-only">측정 종류</legend>
              <div className="tiles" role="radiogroup" aria-label="측정 종류">
                {START_KINDS.map((item) => (
                  <label key={item.value} className="tile">
                    <input
                      type="radio"
                      name={groupName}
                      value={item.value}
                      data-autofocus={tileValue === item.value ? true : undefined}
                      checked={tileValue === item.value}
                      onChange={() => chooseKind(item.value)}
                    />
                    <Icon name={KIND_ICON[item.value]} />
                    <span>{item.label}</span>
                  </label>
                ))}
              </div>
            </fieldset>

            {kind === 'load' && (
              <Segmented
                label="부하 도구"
                value={load.tool}
                options={[
                  { value: 'k6', label: toolChoiceLabel('k6', 'k6', load, loadTools, verifiedTool) },
                  { value: 'jmeter', label: toolChoiceLabel('jmeter', 'JMeter', load, loadTools, verifiedTool) },
                ]}
                onChange={(next) => {
                  toolPicked.current = true
                  setLoad((current) => changeTool(current, next))
                }}
              />
            )}

            {kind === 'llm' && (
              <LlmJobPart
                models={models}
                value={view}
                onChange={setJob}
                onRegister={() => {
                  if (onRegisterModel !== undefined) {
                    onRegisterModel()
                    return
                  }
                  onClose()
                  window.location.hash = routeHref({ name: 'project', id: projectId, tab: 'llm' })
                }}
                errors={fieldErrors}
              />
            )}
            {kind === 'load' && (
              <LoadJobPart
                value={load}
                onChange={setLoad}
                onTools={onToolsLoaded}
                onToolVerified={setVerifiedTool}
                errors={fieldErrors}
                advancedSlot={advancedSlot}
                onOpenAdvanced={() => setAdvancedOpen(true)}
              />
            )}

            <fieldset className="group" data-field="devices">
              <legend>
                장비{' '}
                <Tip label="장비">비밀번호를 비우면 그 장비는 연결하지 않고 건너뜁니다.</Tip>
              </legend>
              <div className="device-lines">
                {pcPending && (
                  <div className="device-line">
                    <label className="check">
                      <input type="checkbox" checked={pcChosen} onChange={(event) => onPcChosenChange(event.target.checked)} />
                      <span className="kind-icon windows" aria-hidden="true">
                        <Icon name="pc" />
                      </span>
                      <span>
                        이 PC
                        <span className="cell-sub">Windows</span>
                      </span>
                    </label>
                  </div>
                )}
                {devices.map((device) => {
                    const on = chosenIds.includes(device.id)
                    const status = statuses[device.id]
                    const kindKey = mapKindOf(device)
                    return (
                      <div key={device.id} className="device-line">
                        <label className="check">
                          <input
                            type="checkbox"
                            checked={on}
                            disabled={needsSetup(device)}
                            onChange={(event) =>
                              onChosenChange(
                                event.target.checked
                                  ? [...chosenIds.filter((id) => id !== device.id), device.id]
                                  : chosenIds.filter((id) => id !== device.id),
                              )
                            }
                          />
                          <span className={`kind-icon ${kindKey}`} aria-hidden="true">
                            <Icon name={iconNameOf(kindKey)} />
                          </span>
                          <span>
                            {device.name}
                            <span className="cell-sub">{device.kind === 'windows' ? kindText(device) : `${kindText(device)} · ${hostText(device)}`}</span>
                          </span>
                        </label>
                        {status !== undefined && device.kind !== 'windows' && (
                          <StateDot tone={toneOf(status)}>{STATUS_LABEL[status]}</StateDot>
                        )}
                        {on && passwordDevices([device]).length > 0 && (
                          <input
                            type="password"
                            autoComplete="new-password"
                            aria-label={`${device.name} 비밀번호`}
                            placeholder="비밀번호 (저장하지 않음)"
                            value={passwords[device.id] ?? ''}
                            onChange={(event) => setPasswords((list) => ({ ...list, [device.id]: event.target.value }))}
                            onBlur={() => checkRow(device)}
                          />
                        )}
                        {onOpenDevice !== undefined && (status === 'needs_setup' || status === 'not_connected') && (
                          <button type="button" aria-label={`${device.name} 설정`} onClick={() => onOpenDevice(device.id)}>
                            설정
                          </button>
                        )}
                        {fingerprintIds.includes(device.id) && <FingerprintLine device={device} onAccepted={() => onConnected?.(device.id)} />}
                        {rowChecks[device.id]?.fingerprint !== undefined && (
                          <FingerprintLine
                            device={device}
                            password={passwords[device.id] ?? ''}
                            known={rowChecks[device.id].fingerprint}
                            onAccepted={() => acceptedRow(device)}
                          />
                        )}
                        {status === 'not_connected' && reasons[device.id] !== undefined && (
                          <span role="status">{reasons[device.id]}</span>
                        )}
                        {rowChecks[device.id] !== undefined && (
                          <span role="status">
                            {rowChecks[device.id].state === 'checking'
                              ? '확인 중…'
                              : rowChecks[device.id].state === 'ok'
                                ? '연결됨'
                                : `연결 안 됨: ${rowChecks[device.id].reason ?? ''}`}
                          </span>
                        )}
                      </div>
                    )
                  })}
                {onAddDevice !== undefined && (
                  <div className="device-line">
                    <Menu
                      label="장비 추가"
                      text="장비 추가"
                      trigger={<Icon name="plus" />}
                      items={[
                        { label: 'Linux', onSelect: () => onAddDevice('linux') },
                        { label: 'Windows', onSelect: () => onAddDevice('windows') },
                        { label: 'Mac', onSelect: () => onAddDevice('mac') },
                        { label: 'VM', onSelect: () => onAddDevice('vm') },
                      ]}
                    />
                  </div>
                )}
                {onlyPcOrNone(devices) && (
                  <div className="device-line">
                    <button
                      type="button"
                      onClick={() => {
                        onClose()
                        window.location.hash = routeHref({ name: 'project', id: projectId, tab: 'map' })
                      }}
                    >
                      장비 탭으로
                    </button>
                  </div>
                )}
              </div>
              {fieldErrors.devices !== undefined && <p className="field-error" role="alert">{fieldErrors.devices}</p>}
            </fieldset>

            <div className="fields">
              <Field label="측정 이름" name="name" error={fieldErrors.name ?? null}>
                {(control) => (
                  <input
                    {...control}
                    value={nameShown}
                    onChange={(event) => {
                      setNameEdited(true)
                      setName(event.target.value)
                    }}
                    onBlur={(event) => {
                      if (event.target.value.trim() === '') {
                        setNameEdited(false) // 비우고 나가면 다시 자동이다
                      }
                    }}
                  />
                )}
              </Field>
              {timeOptions !== null && (
                <div className="field">
                  <span className="label" aria-hidden="true">
                    측정 시간
                  </span>
                  <Segmented
                    label="측정 시간"
                    value={timed ? 'timed' : 'direct'}
                    options={[
                      { value: 'direct', label: timeOptions.direct },
                      { value: 'timed', label: timeOptions.timed },
                    ]}
                    onChange={(next) => setTimed(next === 'timed')}
                  />
                </div>
              )}
            </div>
            {timed && timeOptions !== null && (
              <div className="fields" data-field="duration">
                <div className="wide">
                  <Segmented
                    label="지정한 시간"
                    value={timeChoice}
                    options={[...TIME_PRESETS.map((item) => ({ value: item.value, label: item.label })), { value: CUSTOM_TIME, label: '직접 입력' }]}
                    onChange={chooseTime}
                  />
                </div>
                {timeChoice === CUSTOM_TIME && (
                  <>
                    <Field label="분">
                      {(control) => <input {...control} type="number" min={0} value={minutes} onChange={(event) => setMinutes(event.target.value)} />}
                    </Field>
                    <Field label="초">
                      {(control) => (
                        <input {...control} type="number" min={0} max={59} value={seconds} onChange={(event) => setSeconds(event.target.value)} />
                      )}
                    </Field>
                  </>
                )}
                {fieldErrors.duration !== undefined && <p className="field-error wide" role="alert">{fieldErrors.duration}</p>}
              </div>
            )}

            <details className="more" open={advancedOpen} onToggle={(event) => setAdvancedOpen(event.currentTarget.open)}>
              <summary>고급 설정</summary>
              <div className="stack">
                {kind === 'load' && <div className="stack" ref={setAdvancedSlot} />}
                <Field label="측정 간격(초)" name="interval" error={fieldErrors.interval ?? null}>
                  {(control) => (
                    <input {...control} type="number" min={1} max={60} value={intervalText} onChange={(event) => setIntervalText(event.target.value)} />
                  )}
                </Field>
                {kind !== 'none' && (
                  <>
                    <Field label={IDLE_BEFORE_LABEL} name="idleBefore" error={fieldErrors.idleBefore ?? null}>
                      {(control) => (
                        <input {...control} type="number" min={0} max={600} value={idleBeforeText} onChange={(event) => setIdleBeforeText(event.target.value)} />
                      )}
                    </Field>
                    <Field label={IDLE_AFTER_LABEL} name="idleAfter" error={fieldErrors.idleAfter ?? null}>
                      {(control) => (
                        <input {...control} type="number" min={0} max={600} value={idleAfterText} onChange={(event) => setIdleAfterText(event.target.value)} />
                      )}
                    </Field>
                  </>
                )}
                {kind === 'llm' && <LlmAdvancedFields value={view} onChange={setJob} errors={fieldErrors} />}
              </div>
            </details>

            {droppedNotice.length > 0 && (
              <Alert tone="warn" title={`지워졌거나 접속 정보가 없어 뺐습니다: ${droppedNotice.join(', ')}`} />
            )}
            {waitingFinish && (
              <Alert
                tone="info"
                title="앞 측정을 마무리하는 중입니다."
                actions={
                  <button type="button" onClick={() => (cancelWaitRef.current = true)}>
                    기다리지 않기
                  </button>
                }
              />
            )}
            {topError !== null && (
              <div ref={showAlert}>
                <Alert
                  tone="bad"
                  title={topError}
                  actions={
                    activeId !== null ? (
                      <a className="button" href={routeHref({ name: 'run', id: activeId })}>
                        측정 보기
                      </a>
                    ) : undefined
                  }
                />
              </div>
            )}
            {notice !== null && (
              <div ref={showAlert}>
              <NotStartedAlert
                notice={notice}
                devices={devices}
                passwords={passwords}
                busy={busy}
                onRetry={() => void startRun(false)}
                onRunAnyway={() => void startRun(true)}
              />
              </div>
            )}

            {kind === 'load' && (
              <div data-field="confirm">
                <label className="check">
                  <input
                    type="checkbox"
                    checked={load.confirmed}
                    onChange={(event) => setLoad({ ...load, confirmed: event.target.checked })}
                  />
                  부하를 줘도 되는 대상입니다
                </label>
                {fieldErrors.confirm !== undefined && <p className="field-error" role="alert">{fieldErrors.confirm}</p>}
              </div>
            )}
          </form>
        </Sheet>
      )}
    </>
  )
}

// 연결하지 못한 장비가 있어 시작하지 않았을 때의 안내. 장비마다 이유를 한 줄로 보이고, 처음 보는 서버면 지문과 수락 단추를 보인다.
// 수락해도 측정은 시작하지 않는다. 두 단추는 서로 다른 이름이다.
function NotStartedAlert({
  notice,
  devices,
  passwords,
  busy,
  onRetry,
  onRunAnyway,
}: {
  notice: NotStarted
  devices: Device[]
  passwords: Record<number, string>
  busy: boolean
  onRetry: () => void
  onRunAnyway: () => void
}) {
  const [acceptNote, setAcceptNote] = useState<Record<number, string>>({})
  const [accepting, setAccepting] = useState<number | null>(null)
  const [accepted, setAccepted] = useState<number[]>([]) // 지문을 수락하고 연결까지 확인한 장비
  const allReady = notice.devices.every((device) => accepted.includes(device.id))

  async function accept(device: NotStartedDevice, fingerprint: string) {
    const full = devices.find((item) => item.id === device.id)
    const body: { password?: string; accept_host_key: string } = { accept_host_key: fingerprint }
    if (full !== undefined && needsPassword(full)) {
      body.password = passwords[device.id] ?? ''
    }
    setAccepting(device.id)
    try {
      await api.checkDevice(device.id, body)
      setAccepted((list) => [...list, device.id])
    } catch (caught) {
      setAcceptNote((list) => ({ ...list, [device.id]: isConnectionError(caught) ? '서버에 연결할 수 없습니다.' : messageOf(caught) }))
    } finally {
      setAccepting(null)
    }
  }

  return (
    <Alert
      tone={allReady ? 'info' : 'warn'}
      title={allReady ? '연결을 확인했습니다. 측정은 아직 시작하지 않았습니다.' : notice.message}
      actions={
        <>
          <button type="button" onClick={onRetry} disabled={busy}>
            다시 시작
          </button>
          {!allReady && (
            <button type="button" onClick={onRunAnyway} disabled={busy}>
              서버 값 없이 진행
            </button>
          )}
        </>
      }
    >
      <ul>
        {notice.devices.map((device) => (
          <li key={device.id}>
            {device.name}: {accepted.includes(device.id) ? '연결됨' : deviceReasonText(device)}
          </li>
        ))}
      </ul>
      {notice.devices
        .filter((device) => device.fingerprint !== null && !accepted.includes(device.id))
        .map((device) => {
          const full = devices.find((item) => item.id === device.id)
          const pwMissing = full !== undefined && needsPassword(full) && (passwords[device.id] ?? '') === ''
          return (
            <div key={device.id} className="stack">
              <span>
                {device.name}의 서버 지문: <code>{device.fingerprint}</code>
              </span>
              <span>서버 관리자가 알려 준 지문과 같을 때만 수락하세요.</span>
              {acceptNote[device.id] !== undefined ? (
                <span role="status">{acceptNote[device.id]}</span>
              ) : (
                <div>
                  <button
                    type="button"
                    onClick={() => void accept(device, device.fingerprint ?? '')}
                    disabled={busy || accepting !== null || pwMissing}
                  >
                    지문이 같습니다
                  </button>
                </div>
              )}
              {pwMissing && <span className="field-error">비밀번호 칸에 비밀번호를 입력한 뒤 수락하세요.</span>}
            </div>
          )
        })}
    </Alert>
  )
}
