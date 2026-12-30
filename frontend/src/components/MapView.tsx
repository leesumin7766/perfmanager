// 장비 맵(프로젝트의 "맵" 탭). 가운데는 이 PC, 장비는 아이콘이다. 이름과 주소는 커서를 대면 나온다.
// 연결 상태는 아이콘 옆 기호와 선의 모양으로 보인다. 계산은 map.ts에 있고 여기서는 그리고 묶는다.

import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent } from 'react'
import { api, ApiError, CONNECTION_LOST, type Device, type DeviceLink } from '../api'
import { isConnectionError, messageOf } from '../errors'
import { useOnReconnect } from '../hooks'
import {
  DEVICE_DIAMETER,
  ICON_FILL,
  NUDGE_PX,
  SELF_DIAMETER,
  STATUS_LABEL,
  checkAllMessage,
  checkedText,
  kindText,
  clampPixel,
  effectivePosition,
  prunePending,
  type Pending,
  clampRatioFor,
  finishCheck,
  freeSpot,
  hostText,
  isDragStart,
  lineEnds,
  linkStyle,
  mapKindOf,
  needsSetup,
  nextChecks,
  nextName,
  popupPlacement,
  resetCheck,
  setOutcome,
  startCheck,
  statusOf,
  usesPassword,
  type CheckOutcome,
  type CheckState,
  type CheckStates,
  type MapStatus,
} from '../map'
import { passwordDevices } from '../runRequest'
import { KindIcon, StatusMark } from './MapIcons'
import { DeviceSheet, SelfSheet } from './DeviceSheet'
import { toast } from './toastStore'
import { ADD_LABEL, addMenuKinds, legendStatuses, type AddKind } from '../deviceRules'
import { isConnected } from '../kinds'
import { Alert, ConfirmDialog, Icon, Menu, Segmented } from './ui'
import { MapList } from './MapList'

const MAP_HEIGHT = 460
const SELF_ID = -1 // 팝업에서 가운데 이 PC를 가리키는 번호
const BURST_MS = 60_000 // 측정 시작 칸을 열고 나서 자동 확인을 돌리는 시간
const TICK_MS = 30_000 // 오래된 결과를 지우려고 이 간격으로 현재 시각을 다시 본다
const DEFAULT_WIDTH = 640
const MENU_WIDTH = 160

type MapMenu = { kind: 'device'; id: number; x: number; y: number } | { kind: 'link'; id: number; x: number; y: number }
type Size = { w: number; h: number }
type Point = { x: number; y: number }

// 저장된 위치가 없는 장비는 빈자리에 차례로 놓는다. 저장하지는 않는다(옮기면 그때 저장한다).
function positionsOf(devices: Device[], size: Size): Record<number, Point> {
  const known: Point[] = []
  const out: Record<number, Point> = {}
  for (const device of devices) {
    if (device.map_x !== null && device.map_y !== null) {
      out[device.id] = { x: device.map_x, y: device.map_y }
      known.push(out[device.id])
    }
  }
  for (const device of devices) {
    if (out[device.id] === undefined) {
      const spot = freeSpot(known, size)
      out[device.id] = spot
      known.push(spot)
    }
  }
  return out
}

// 처음 보는 서버라서 지문을 확인해야 하는 오류인가
function unknownHostKey(caught: unknown): boolean {
  if (!(caught instanceof ApiError)) {
    return false
  }
  const detail = caught.detail
  return detail !== null && typeof detail === 'object' && 'code' in detail && detail.code === 'unknown_host_key'
}

export function MapView({
  projectId,
  devices,
  links,
  chosenIds,
  onChosenChange,
  onChanged,
  active,
  resetSignal,
  view,
  onViewChange,
  onOpenStart,
  onStatusChange,
  pcChosen = true,
  checkSignal = 0,
  connected = null,
  openDevice = null,
}: {
  projectId: number
  devices: Device[]
  links: DeviceLink[]
  chosenIds: number[]
  onChosenChange: (ids: number[]) => void
  onChanged: () => void
  active: boolean // 이 탭이 보이는 중인지. 숨기면 자동 확인과 비밀번호를 멈춘다.
  resetSignal?: { ids: number[]; n: number } // 접속 정보가 바뀐 장비 번호들(다시 읽기에서 온다)
  view: 'map' | 'list' // 맵 또는 목록 보기. 탭 주소가 정한다
  onViewChange: (view: 'map' | 'list') => void
  onOpenStart: () => void // 측정 시작 칸을 연다
  onStatusChange?: (statuses: Partial<Record<number, MapStatus>>, reasons: Partial<Record<number, string>>, fingerprintIds: number[]) => void // 장비마다 연결 상태, 이유, 지문 수락이 필요한 장비
  pcChosen?: boolean // 아직 등록하지 않은 이 PC를 새 측정 칸에서 고른 채인가(맵의 표시와 같게 한다)
  checkSignal?: number // 측정 시작 칸을 열 때마다 바뀐다. 잠깐 자동 확인을 돌린다(탭이 안 보여도)
  connected?: { id: number; seq: number } | null // 시작 칸에서 연결이 확인된 장비. seq가 바뀔 때마다 연결됨으로 본다
  openDevice?: { id: number; n: number; fresh?: boolean } | null // 새 측정 칸이 연 장비(신호 번호가 바뀌면 연다). fresh면 장비 추가로 막 만든 것이다
}) {
  const boxRef = useRef<HTMLDivElement>(null)
  const menuRef = useRef<HTMLDivElement>(null)
  const returnFocusRef = useRef<HTMLElement | null>(null)
  const [size, setSize] = useState<Size>({ w: DEFAULT_WIDTH, h: MAP_HEIGHT })
  const [states, setStates] = useState<CheckStates>({})
  const statesRef = useRef<CheckStates>(states)
  const [now, setNow] = useState(() => Date.now())
  const [visible, setVisible] = useState(() => typeof document === 'undefined' || document.visibilityState !== 'hidden')
  const [forcedSince, setForcedSince] = useState<number | null>(null)
  const [selected, setSelected] = useState<number | 'self' | null>(null)
  const [freshId, setFreshId] = useState<number | null>(null) // 장비 추가나 복사로 막 만든 장비(닫을 때 빈 채로면 지운다)
  const [copiedId, setCopiedId] = useState<number | null>(null) // 위 장비가 복사본이면 그 번호(복사한 사용자 이름은 빈 것으로 치지 않는다)
  const [hoverId, setHoverId] = useState<number | null>(null)
  const [focusId, setFocusId] = useState<number | null>(null)
  const [dragging, setDragging] = useState<{ id: number; offX: number; offY: number; startX: number; startY: number; moved: boolean } | null>(null)
  // 끌거나 화살표로 옮긴 자리. 저장이 끝나 새 값이 와도 지우지 않는다. 저장에 실패했을 때만 지운다.
  const [pending, setPending] = useState<Record<number, Pending>>({})
  const [menu, setMenu] = useState<MapMenu | null>(null)
  const [linkMode, setLinkMode] = useState(false)
  const [linkFrom, setLinkFrom] = useState<number | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [confirmId, setConfirmId] = useState<number | null>(null)
  const suppressClick = useRef(false)
  const confirmReturnRef = useRef<HTMLElement | null>(null)
  // 저장 순서: 한 장비의 저장은 차례로 보낸다. 마지막으로 원하는 자리만 보낸다.
  const wanted = useRef<Record<number, Point>>({})
  const sending = useRef<Set<number>>(new Set())

  // 이 PC(Windows)는 가운데 단추 하나로만 그린다. 목록에는 있지만 맵의 장비 아이콘으로는 그리지 않는다.
  const windowsDevice = devices.find((device) => device.kind === 'windows') ?? null
  const mapDevices = useMemo(() => devices.filter((device) => device.kind !== 'windows'), [devices])
  const stored = useMemo(() => positionsOf(mapDevices, size), [mapDevices, size])
  const byId = useMemo(() => new Map(devices.map((device) => [device.id, device])), [devices])
  // 장비마다 연결 상태를 부모에게 알린다(측정 시작 칸의 점에 쓴다). 바뀐 때만 알린다.
  const lastStatusKey = useRef('')
  useEffect(() => {
    const next: Partial<Record<number, MapStatus>> = {}
    const reasons: Partial<Record<number, string>> = {}
    const fingerprintIds: number[] = []
    for (const device of devices) {
      next[device.id] = statusOf(device, states[device.id], now)
      const reason = states[device.id]?.outcome?.reason
      if (next[device.id] === 'not_connected' && reason !== undefined) {
        reasons[device.id] = reason // 연결 안 된 줄에 보일 한 줄 이유
      }
      if (next[device.id] === 'not_connected' && states[device.id]?.outcome?.fingerprintNeeded) {
        fingerprintIds.push(device.id) // 처음 보는 서버: 그 줄에서 지문을 수락할 수 있다
      }
    }
    const key = JSON.stringify([next, reasons, fingerprintIds])
    if (key !== lastStatusKey.current) {
      lastStatusKey.current = key
      onStatusChange?.(next, reasons, fingerprintIds)
    }
  }, [devices, states, now, onStatusChange])
  const measuredIds = new Set(chosenIds)
  const center = { x: size.w / 2, y: size.h / 2 }
  const selfRadius = SELF_DIAMETER / 2
  const deviceRadius = DEVICE_DIAMETER / 2

  // 삭제를 묻는 장비. 목록에서 사라지면 질문도 없어진다(파생 값).
  const confirmDevice = confirmId !== null ? byId.get(confirmId) ?? null : null
  // 현재 자리(비율): 옮긴 자리가 있고 저장된 자리가 그 뒤 바뀌지 않았으면 옮긴 자리, 아니면 저장된 자리
  const ratioOf = (id: number): Point => effectivePosition(pending[id], stored[id] ?? { x: 0.5, y: 0.5 })
  const baseOf = (id: number): Point => stored[id] ?? { x: 0.5, y: 0.5 }

  // 다시 읽기에서 접속 정보가 바뀐 장비만 연결 상태를 지운다.
  useEffect(() => {
    if (resetSignal && resetSignal.n > 0) {
      resetSignal.ids.forEach((id) => connectionChanged(id))
    }
    // 신호 번호가 바뀔 때만 한다
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [resetSignal?.n])

  // 서버와 다시 연결되면 모든 연결 확인을 다시 한다(끊겨서 확인 전이 된 장비도 포함).
  useOnReconnect(() => setForcedSince(Date.now()))
  const pixelOf = (id: number, radius = deviceRadius): Point => clampPixel(ratioOf(id), size, radius)

  function place(next: CheckStates) {
    statesRef.current = next
    setStates(next)
  }

  // 화면의 크기를 따라간다. 선도 같은 크기로 다시 그린다.
  useEffect(() => {
    const box = boxRef.current
    if (!box) {
      return
    }
    const update = () => setSize({ w: box.clientWidth || DEFAULT_WIDTH, h: MAP_HEIGHT })
    update()
    const observer = new ResizeObserver(update)
    observer.observe(box)
    return () => observer.disconnect()
  }, [])

  // 측정 시작 칸을 열면 잠깐(BURST_MS) 자동 확인을 돌린다. 키 장비의 확인은 맵과 같은 규칙이다.
  const [burstUntil, setBurstUntil] = useState(0)
  useEffect(() => {
    if (openDevice === null) {
      return
    }
    const timer = window.setTimeout(() => {
      setSelected(openDevice.id)
      setFreshId(openDevice.fresh === true ? openDevice.id : null)
    }, 0)
    return () => window.clearTimeout(timer)
  }, [openDevice])
  useEffect(() => {
    if (checkSignal === 0) {
      return
    }
    const timer = window.setTimeout(() => setBurstUntil(Date.now() + BURST_MS), 0)
    return () => window.clearTimeout(timer)
  }, [checkSignal])
  const bursting = burstUntil > 0 && now < burstUntil
  useEffect(() => {
    if (active || !bursting) {
      return
    }
    const timer = window.setInterval(() => setNow(Date.now()), TICK_MS)
    return () => window.clearInterval(timer)
  }, [active, bursting])

  // 탭이 보이는 동안 주기적으로 시각을 다시 보고, 숨겨진 창에서는 자동 확인을 멈춘다.
  useEffect(() => {
    const onVisibility = () => setVisible(document.visibilityState !== 'hidden')
    document.addEventListener('visibilitychange', onVisibility)
    return () => document.removeEventListener('visibilitychange', onVisibility)
  }, [])
  useEffect(() => {
    if (!active) {
      return
    }
    const first = window.setTimeout(() => setNow(Date.now()), 0) // 다시 보일 때 한 번 더 본다
    const timer = window.setInterval(() => setNow(Date.now()), TICK_MS)
    return () => {
      window.clearTimeout(first)
      window.clearInterval(timer)
    }
  }, [active])

  // 확인 한 번을 시작하고 결과를 적는다. 연결 문제는 '연결 안 됨'으로 적고 이유를 보인다.
  function runCheck(device: Device) {
    const started = startCheck(statesRef.current, device.id)
    place(started.states)
    const seq = started.seq
    const done = (outcome: CheckOutcome) => place(finishCheck(statesRef.current, device.id, seq, outcome))
    api.checkDevice(device.id, {}).then(
      () => done({ ok: true, at: Date.now() }),
      (caught: unknown) => {
        if (unknownHostKey(caught)) {
          done({ ok: false, at: Date.now(), reason: '처음 접속하는 서버입니다. 지문을 확인하세요.', fingerprintNeeded: true })
        } else if (isConnectionError(caught)) {
          // 서버와 연결이 끊긴 것은 장비의 "연결 안 됨"이 아니다. 확인 전으로 두고 연결이 돌아오면 다시 확인한다.
          done({ ok: false, at: Date.now(), reason: CONNECTION_LOST, unknown: true })
        } else {
          done({ ok: false, at: Date.now(), reason: messageOf(caught) })
        }
      },
    )
  }

  // 자동 확인과 "모두 연결 확인"은 같은 대기열이다. 최대 4대씩, 끝나면 다음 장비를 바로 잇는다.
  useEffect(() => {
    if ((!active && !bursting) || !visible) {
      return
    }
    for (const id of nextChecks(mapDevices, statesRef.current, now, forcedSince)) {
      const device = byId.get(id)
      if (device) {
        runCheck(device)
      }
    }
    // runCheck는 최신 상태를 ref로 읽으므로 의존성에 넣지 않는다.
  }, [active, bursting, visible, mapDevices, now, states, forcedSince, byId])

  // 시작 칸에서 지문을 수락하거나 비밀번호 확인이 되면 맵도 바로 연결됨으로 본다.
  useEffect(() => {
    if (connected == null) {
      return
    }
    const timer = window.setTimeout(() => {
      const next = setOutcome(statesRef.current, connected.id, { ok: true, at: Date.now() })
      statesRef.current = next
      setStates(next)
    }, 0)
    return () => window.clearTimeout(timer)
  }, [connected])

  // 접속 정보가 바뀐 장비는 이전 결과를 지운다. 늦게 온 결과는 번호가 달라 버려진다.
  function connectionChanged(id: number) {
    place(resetCheck(statesRef.current, id))
  }

  // 장비 아래 칸의 수동 확인 결과
  function outcomeFromManual(id: number, ok: boolean, reason?: string, fingerprintNeeded?: boolean) {
    place(setOutcome(statesRef.current, id, { ok, at: Date.now(), reason, fingerprintNeeded }))
  }

  function checkAll() {
    const keyedCount = mapDevices.filter((device) => isConnected(device.kind) && !needsSetup(device) && !usesPassword(device)).length
    const passwordCount = passwordDevices(mapDevices.filter((device) => usesPassword(device))).length
    if (keyedCount > 0) {
      setForcedSince(Date.now())
    }
    toast(checkAllMessage(keyedCount, passwordCount))
  }

  // 장비 하나의 연결 확인. 접속 정보나 비밀번호가 필요하면 입력할 수 있게 설정 칸을 연다.
  function checkOne(device: Device) {
    if (needsSetup(device) || usesPassword(device)) {
      setSelected(device.id)
      return
    }
    runCheck(device)
  }

  function closeMenu() {
    setMenu(null)
    returnFocusRef.current?.focus()
  }

  // 장비 복사: 종류, 포트, 사용자 이름, 키 경로, VM을 넣은 새 장비를 만들고 그 설정 칸을 연다.
  // 주소와 비밀번호는 복사하지 않는다(같은 설정의 다른 서버는 주소만 넣으면 된다).
  async function copyDevice(device: Device) {
    const base = device.kind === 'windows_remote' ? 'Windows' : device.kind === 'mac' ? 'Mac' : device.is_vm ? 'VM' : 'Linux'
    const name = nextName(base, devices.map((item) => item.name))
    const spot = freeSpot(mapDevices.map((item) => ratioOf(item.id)), size)
    try {
      const created = await api.createDevice(projectId, {
        name,
        kind: device.kind,
        port: device.port ?? undefined,
        username: device.username ?? undefined,
        key_path: device.key_path ?? undefined,
        is_vm: device.is_vm,
        map_x: spot.x,
        map_y: spot.y,
      })
      // 복사본도 장비 추가와 같이 주소부터 연다. 비운 채 닫으면 이 장비만 지운다
      setFreshId(created.id)
      setCopiedId(created.id)
      setSelected(created.id)
      setNotice(null)
      onChanged()
    } catch (caught) {
      setNotice(isConnectionError(caught) ? null : messageOf(caught))
    }
  }

  // 장비 추가 메뉴의 항목을 만든다. VM은 Linux로 만들고 OS는 장비 시트에서 고른다.
  async function addDevice(kind: Exclude<AddKind, 'pc'>) {
    const known = mapDevices.map((device) => ratioOf(device.id))
    const spot = freeSpot(known, size)
    const base = { windows: 'Windows', linux: 'Linux', mac: 'Mac', vm: 'VM' } as const
    const name = nextName(base[kind], devices.map((device) => device.name))
    const body =
      kind === 'windows'
        ? { kind: 'windows_remote' as const }
        : kind === 'mac'
          ? { kind: 'mac' as const }
          : { kind: 'linux' as const, is_vm: kind === 'vm' }
    try {
      const created = await api.createDevice(projectId, { name, ...body, map_x: spot.x, map_y: spot.y })
      setSelected(created.id)
      setFreshId(created.id)
      setNotice(null)
      onChanged()
    } catch (caught) {
      setNotice(isConnectionError(caught) ? null : messageOf(caught))
    }
  }

  function closeConfirm() {
    setConfirmId(null)
    setNotice(null)
    confirmReturnRef.current?.focus()
  }

  // 이 PC를 측정에 넣거나 뺀다. 맵 가운데 설정과 목록이 이 함수를 같이 쓴다. 등록되어 있지 않으면 켤 때 등록한다.
  async function setWindowsMeasured(on: boolean) {
    if (windowsDevice) {
      onChosenChange(on ? [...chosenIds, windowsDevice.id] : chosenIds.filter((id) => id !== windowsDevice.id))
      return
    }
    if (!on) {
      return
    }
    try {
      const created = await api.createDevice(projectId, { name: '이 PC', kind: 'windows' })
      setNotice(null)
      onChanged()
      onChosenChange([...chosenIds, created.id])
    } catch (caught) {
      setNotice(isConnectionError(caught) ? null : messageOf(caught))
    }
  }

  async function deleteDevice(device: Device) {
    setConfirmId(null)
    closeMenu()
    try {
      await api.deleteDevice(device.id)
      if (selected === device.id) {
        setSelected(null)
      }
      setNotice(null)
      onChanged()
    } catch (caught) {
      toast(messageOf(caught), 'bad') // 설정 칸이 열려 있어도 보이게 알림으로 띄운다
    }
  }

  // 화면 안에서 한 번 묻는다(브라우저의 확인 창은 쓰지 않는다).
  function askDelete(device: Device) {
    setMenu(null)
    // 질문은 알림 글이 아니라 확인 상태에서 만든다. 닫히면 누르던 장비로 돌아간다.
    confirmReturnRef.current = returnFocusRef.current ?? (document.activeElement as HTMLElement | null)
    setConfirmId(device.id)
  }

  async function removeLink(id: number) {
    closeMenu()
    try {
      await api.deleteLink(id)
      onChanged()
    } catch (caught) {
      setNotice(isConnectionError(caught) ? null : messageOf(caught))
    }
  }

  async function saveLink(a: number, b: number) {
    setLinkMode(false)
    setLinkFrom(null)
    try {
      await api.createLink(projectId, a, b)
      setNotice(null)
      onChanged()
    } catch (caught) {
      setNotice(isConnectionError(caught) ? null : messageOf(caught))
    }
  }

  function chooseNode(id: number) {
    if (linkMode) {
      if (linkFrom === null) {
        setLinkFrom(id)
        return
      }
      if (linkFrom === id) {
        setLinkFrom(null)
        return
      }
      void saveLink(linkFrom, id)
      return
    }
    setSelected(id)
    setMenu(null)
  }

  // 옮기기 저장. 한 장비는 한 번에 하나만 보내고, 기다리는 동안 새로 정한 자리는 마지막 것만 보낸다.
  // 실패하면 원래 자리로 돌린다.
  function saveMove(id: number, ratio: Point) {
    wanted.current[id] = ratio
    if (sending.current.has(id)) {
      return
    }
    sending.current.add(id)
    void drainSaves(id)
  }

  async function drainSaves(id: number) {
    while (wanted.current[id] !== undefined) {
      const ratio = wanted.current[id]
      delete wanted.current[id]
      try {
        await api.updateDevice(id, { map_x: ratio.x, map_y: ratio.y })
      } catch (caught) {
        delete wanted.current[id]
        setPending((current) => {
          const next = { ...current }
          delete next[id]
          return next
        })
        setNotice(isConnectionError(caught) ? null : `위치를 저장하지 못했습니다. ${messageOf(caught)}`)
        break
      }
    }
    sending.current.delete(id)
    onChanged()
  }

  // 자리를 새로 옮길 때 기준은 지금 저장된 자리다(옮기는 동안 저장된 자리가 바뀌면 옮긴 자리는 버린다).
  function moveTo(id: number, ratio: Point) {
    setPending((current) => ({ ...prunePending(current, stored), [id]: { ratio, base: baseOf(id) } }))
  }

  function pointIn(event: { clientX: number; clientY: number }): Point {
    const rect = boxRef.current?.getBoundingClientRect()
    return rect ? { x: event.clientX - rect.left, y: event.clientY - rect.top } : { x: 0, y: 0 }
  }

  // 끌기: 누른 곳과 중심의 차이를 유지한다. 5px보다 적게 움직이면 누른 것으로 본다.
  function onNodePointerDown(event: PointerEvent<HTMLButtonElement>, id: number) {
    if (event.button !== 0 || linkMode) {
      return
    }
    const point = pointIn(event)
    const at = pixelOf(id)
    suppressClick.current = false // 이전 끌기 뒤에 남은 표시가 이번 누르기를 삼키지 않게 한다
    setDragging({ id, offX: point.x - at.x, offY: point.y - at.y, startX: point.x, startY: point.y, moved: false })
    event.currentTarget.setPointerCapture(event.pointerId)
  }

  function onNodePointerMove(event: PointerEvent<HTMLButtonElement>) {
    if (!dragging) {
      return
    }
    const point = pointIn(event)
    if (!dragging.moved && !isDragStart(point.x - dragging.startX, point.y - dragging.startY)) {
      return
    }
    const ratio = clampRatioFor({ x: point.x - dragging.offX, y: point.y - dragging.offY }, size, deviceRadius)
    setDragging({ ...dragging, moved: true })
    moveTo(dragging.id, ratio)
  }

  function endDrag(event: PointerEvent<HTMLButtonElement>, cancelled: boolean) {
    if (!dragging) {
      return
    }
    const { id, moved } = dragging
    setDragging(null)
    try {
      event.currentTarget.releasePointerCapture(event.pointerId)
    } catch {
      // 이미 풀렸으면 괜찮다
    }
    if (!moved) {
      return
    }
    suppressClick.current = true
    if (cancelled) {
      setPending((current) => {
        const next = { ...current }
        delete next[id]
        return next
      })
      return
    }
    const ratio = pending[id]?.ratio
    if (ratio) {
      saveMove(id, ratio)
    }
  }

  // 화살표 키: 지금 자리(옮긴 자리 포함)에서 10px씩 옮긴다. 빨리 눌러도 쌓인다.
  function onNodeKeyDown(event: KeyboardEvent<HTMLButtonElement>, device: Device) {
    const steps: Record<string, [number, number]> = {
      ArrowLeft: [-NUDGE_PX, 0],
      ArrowRight: [NUDGE_PX, 0],
      ArrowUp: [0, -NUDGE_PX],
      ArrowDown: [0, NUDGE_PX],
    }
    const step = steps[event.key]
    if (step) {
      event.preventDefault()
      const at = pixelOf(device.id)
      const ratio = clampRatioFor({ x: at.x + step[0], y: at.y + step[1] }, size, deviceRadius)
      moveTo(device.id, ratio)
      saveMove(device.id, ratio)
      return
    }
    if (event.key === 'Delete') {
      event.preventDefault()
      askDelete(device)
      return
    }
    if ((event.key === 'F10' && event.shiftKey) || event.key === 'ContextMenu') {
      event.preventDefault()
      openDeviceMenu(device, event.currentTarget)
    }
  }

  function openDeviceMenu(device: Device, element: HTMLElement) {
    if (device.kind === 'windows') {
      return // 이 PC에는 메뉴가 없다
    }
    returnFocusRef.current = element
    const rect = element.getBoundingClientRect()
    const box = boxRef.current?.getBoundingClientRect()
    setMenu({ kind: 'device', id: device.id, x: rect.left - (box?.left ?? 0) + rect.width, y: rect.top - (box?.top ?? 0) })
  }

  function openLinkMenu(event: { clientX: number; clientY: number; preventDefault(): void }, id: number, element: HTMLElement) {
    event.preventDefault()
    returnFocusRef.current = element
    const point = pointIn(event)
    setMenu({ kind: 'link', id, x: point.x, y: point.y })
  }

  // 메뉴가 열리면 첫 항목에 초점을 준다.
  useEffect(() => {
    if (menu) {
      menuRef.current?.querySelector<HTMLButtonElement>('[role="menuitem"]')?.focus()
    }
  }, [menu])

  // 메뉴는 바깥을 누르면 닫힌다.
  useEffect(() => {
    if (!menu) {
      return
    }
    function onDown(event: globalThis.PointerEvent) {
      if (menuRef.current && !menuRef.current.contains(event.target as Node)) {
        setMenu(null)
      }
    }
    document.addEventListener('pointerdown', onDown)
    return () => document.removeEventListener('pointerdown', onDown)
  }, [menu])

  // Esc는 메뉴 → 선 잇기 순서로 그만둔다. 시트와 확인 질문은 자기 Esc를 가진다.
  useEffect(() => {
    function onKey(event: globalThis.KeyboardEvent) {
      if (event.key !== 'Escape') {
        return
      }
      if (menu) {
        closeMenu()
        return
      }
      if (linkMode) {
        setLinkMode(false)
        setLinkFrom(null)
        setNotice(null)
      }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  })

  function onMenuKey(event: KeyboardEvent<HTMLDivElement>) {
    const items = Array.from(menuRef.current?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]') ?? [])
    const index = items.indexOf(document.activeElement as HTMLButtonElement)
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      const next = event.key === 'ArrowDown' ? index + 1 : index - 1
      items[(next + items.length) % items.length]?.focus()
    }
  }

  // 메뉴 자리: 오른쪽이나 아래 가장자리에서 맵 밖으로 나가지 않게 한다.
  // 메뉴 높이를 미리 재지 않는다. 맵의 아래쪽 절반에서 열면 아래를 기준으로 붙여 높이와 상관없이 맵 안에 둔다.
  const menuPlace: { left: number; top?: number; bottom?: number } | null = menu
    ? {
        left: Math.max(0, Math.min(menu.x, size.w - MENU_WIDTH)),
        ...(menu.y > size.h / 2 ? { bottom: Math.max(0, size.h - menu.y) } : { top: Math.max(0, menu.y) }),
      }
    : null

  // 팝업: 커서를 대거나 키보드 초점이 가면 나온다. 끌거나 메뉴를 여는 동안은 숨긴다.
  const popupId = dragging || menu ? null : focusId ?? hoverId
  const popupDevice = popupId !== null ? byId.get(popupId) ?? null : null

  const linkPath = (link: DeviceLink) => {
    const a = byId.get(link.a_id)
    const b = byId.get(link.b_id)
    if (!a || !b || a.kind === 'windows' || b.kind === 'windows') {
      return null
    }
    return lineEnds(pixelOf(a.id), pixelOf(b.id), deviceRadius, deviceRadius)
  }

  const presentStatuses = mapDevices.map((device) => statusOf(device, states[device.id], now))
  // "장비 추가" 메뉴(도구 줄과 빈 맵에서 같이 쓴다)
  const addItems = addMenuKinds(windowsDevice !== null).map((kind) => ({
    label: ADD_LABEL[kind],
    onSelect: () => (kind === 'pc' ? void setWindowsMeasured(true) : void addDevice(kind)),
  }))
  const selectedDevice = typeof selected === 'number' ? byId.get(selected) ?? null : null
  const selfSelected = selected === 'self' || selectedDevice?.kind === 'windows'
  // 아직 등록하지 않은 이 PC는 새 측정 칸에서 고른 상태를 그대로 보인다
  const selfMeasured = windowsDevice !== null ? measuredIds.has(windowsDevice.id) : pcChosen

  return (
    <div className="map-view">
      <div className="toolbar" role="toolbar" aria-label="장비 조작">
        <Segmented<'map' | 'list'>
          label="장비 보기"
          value={view}
          options={[
            { value: 'map', label: '맵' },
            { value: 'list', label: '목록' },
          ]}
          onChange={onViewChange}
        />
        <div className="spacer" />
        <button type="button" onClick={checkAll}>
          <Icon name="refresh" />
          모두 연결 확인
        </button>
        <Menu label="장비 추가" text="장비 추가" trigger={<Icon name="plus" />} items={addItems} />
        <button type="button" className="primary" onClick={onOpenStart}>
          새 측정
        </button>
      </div>

      {notice !== null && <Alert tone="bad" title={notice} />}

      {view === 'list' && (
        <MapList
          devices={devices}
          links={links}
          states={states}
          now={now}
          chosenIds={chosenIds}
          onChosenChange={onChosenChange}
          windowsDevice={windowsDevice}
          onWindowsMeasured={(on) => void setWindowsMeasured(on)}
          onSettings={(device) => setSelected(device === null || device.kind === 'windows' ? 'self' : device.id)}
          onCheck={checkOne}
          onAskDelete={askDelete}
          onCopy={(device) => void copyDevice(device)}
          onRemoveLink={(id) => void removeLink(id)}
          onAddLink={(a, b) => void saveLink(a, b)}
        />
      )}

      <div className="map-frame">
      <div
        ref={boxRef}
        hidden={view !== 'map'}
        className={`map-box${linkMode ? ' link-mode' : ''}`}
        style={{ height: MAP_HEIGHT }}
        onClick={(event) => {
          if (event.target === event.currentTarget) {
            setMenu(null)
          }
        }}
      >
        <svg className="map-lines" width={size.w} height={size.h} aria-hidden="true" focusable="false">
          {mapDevices.map((device) => {
            const status = statusOf(device, states[device.id], now)
            const style = linkStyle(status)
            const ends = lineEnds(center, pixelOf(device.id), selfRadius, deviceRadius)
            return (
              <line
                key={`auto-${device.id}`}
                x1={ends.from.x}
                y1={ends.from.y}
                x2={ends.to.x}
                y2={ends.to.y}
                className={`map-line tone-${style.tone}${style.dashed ? ' dashed' : ''}`}
              />
            )
          })}
          {links.map((link) => {
            const path = linkPath(link)
            if (!path) {
              return null
            }
            return (
              <g key={`link-${link.id}`} className="map-link">
                <line x1={path.from.x} y1={path.from.y} x2={path.to.x} y2={path.to.y} className="map-link-line" />
                <line
                  x1={path.from.x}
                  y1={path.from.y}
                  x2={path.to.x}
                  y2={path.to.y}
                  className="map-link-hit"
                  onClick={(event) => {
                    returnFocusRef.current = event.currentTarget as unknown as HTMLElement
                    const point = pointIn(event)
                    setMenu({ kind: 'link', id: link.id, x: point.x, y: point.y })
                  }}
                  onContextMenu={(event) => openLinkMenu(event, link.id, event.currentTarget as unknown as HTMLElement)}
                />
              </g>
            )
          })}
        </svg>

        {/* 가운데: 이 PC. 아이콘만 보이고 이름과 설명은 팝업에 나온다. */}
        <button
          type="button"
          className={`map-node kind-windows self${selfSelected ? ' selected' : ''}${selfMeasured ? ' measured' : ''}`}
          style={{ width: SELF_DIAMETER, height: SELF_DIAMETER, left: center.x, top: center.y }}
          aria-label={`${windowsDevice?.name ?? '이 PC'}, Windows, ${selfMeasured ? '측정함' : '측정하지 않음'}`}
          aria-pressed={selfSelected}
          onMouseEnter={() => setHoverId(SELF_ID)}
          onMouseLeave={() => setHoverId(null)}
          onFocus={() => setFocusId(SELF_ID)}
          onBlur={() => setFocusId(null)}
          onClick={() => {
            if (!linkMode) {
              setSelected('self')
            }
          }}
        >
          <span className="map-icon" style={{ width: SELF_DIAMETER * ICON_FILL, height: SELF_DIAMETER * ICON_FILL }}>
            <KindIcon kind="windows" />
          </span>
        </button>

        {mapDevices.map((device) => {
          const kind = mapKindOf(device)
          const status: MapStatus = statusOf(device, states[device.id], now)
          const at = pixelOf(device.id)
          const measured = measuredIds.has(device.id)
          const isSelected = selected === device.id
          const label = `${device.name}, ${kindText(device)}, ${STATUS_LABEL[status]}, ${measured ? '측정함' : '측정하지 않음'}`
          return (
            <button
              key={device.id}
              type="button"
              className={`map-node kind-${kind} status-${status}${measured ? ' measured' : ''}${isSelected ? ' selected' : ''}${dragging?.id === device.id && dragging.moved ? ' dragging' : ''}`}
              style={{ width: DEVICE_DIAMETER, height: DEVICE_DIAMETER, left: at.x, top: at.y }}
              aria-label={label}
              aria-describedby={popupDevice?.id === device.id ? `map-popup-${device.id}` : undefined}
              aria-pressed={isSelected}
              onPointerDown={(event) => onNodePointerDown(event, device.id)}
              onPointerMove={onNodePointerMove}
              onPointerUp={(event) => endDrag(event, false)}
              onPointerCancel={(event) => endDrag(event, true)}
              onMouseEnter={() => setHoverId(device.id)}
              onMouseLeave={() => setHoverId(null)}
              onFocus={() => setFocusId(device.id)}
              onBlur={() => setFocusId(null)}
              onKeyDown={(event) => onNodeKeyDown(event, device)}
              onContextMenu={(event) => {
                event.preventDefault()
                openDeviceMenu(device, event.currentTarget)
              }}
              onClick={() => {
                if (suppressClick.current) {
                  suppressClick.current = false
                  return
                }
                chooseNode(device.id)
              }}
            >
              <span className="map-icon" style={{ width: DEVICE_DIAMETER * ICON_FILL, height: DEVICE_DIAMETER * ICON_FILL }}>
                <KindIcon kind={kind} />
              </span>
              {linkMode && linkFrom === device.id && <span className="map-label">이 장비</span>}
              <span className={`map-badge status-${status}`} aria-hidden="true">
                <StatusMark status={status} />
              </span>
            </button>
          )
        })}

        {popupDevice && (
          <MapPopup
            device={popupDevice}
            status={statusOf(popupDevice, states[popupDevice.id], now)}
            state={states[popupDevice.id]}
            anchor={{ ...pixelOf(popupDevice.id), radius: deviceRadius }}
            box={size}
            measured={measuredIds.has(popupDevice.id)}
          />
        )}
        {!popupDevice && (hoverId === SELF_ID || focusId === SELF_ID) && (
          <div className="map-popup" role="tooltip" style={{ left: center.x - 110, top: center.y - selfRadius - 110 }}>
            <strong>{windowsDevice?.name ?? '이 PC'}</strong>
            <div>종류: Windows</div>
            <div>{selfMeasured ? '측정함' : '측정하지 않음'}</div>
          </div>
        )}

        {menu && menuPlace && (
          <div ref={menuRef} className="menu map-menu" role="menu" style={{ left: menuPlace.left, top: menuPlace.top, bottom: menuPlace.bottom }} onKeyDown={onMenuKey}>
            {menu.kind === 'device' && byId.get(menu.id) && (
              <DeviceMenuItems
                device={byId.get(menu.id) as Device}
                measured={measuredIds.has(menu.id)}
                onSettings={() => {
                  setMenu(null)
                  setSelected(menu.id)
                }}
                onCheck={() => {
                  closeMenu()
                  checkOne(byId.get(menu.id) as Device)
                }}
                onMeasured={(on) => {
                  closeMenu()
                  onChosenChange(on ? [...chosenIds, menu.id] : chosenIds.filter((id) => id !== menu.id))
                }}
                onDelete={() => askDelete(byId.get(menu.id) as Device)}
                onCopy={() => {
                  closeMenu()
                  void copyDevice(byId.get(menu.id) as Device)
                }}
              />
            )}
            {menu.kind === 'link' && (
              <button type="button" role="menuitem" onClick={() => void removeLink(menu.id)}>
                선 삭제
              </button>
            )}
          </div>
        )}
      </div>

      {view === 'map' && (
        <>
          <div className="map-tools">
            <button
              type="button"
              disabled={mapDevices.length < 2}
              aria-pressed={linkMode}
              onClick={() => {
                setLinkMode(!linkMode)
                setLinkFrom(null)
              }}
            >
              선 잇기
            </button>
          </div>
          {linkMode && (
            <div className="map-hint" role="status">
              <span>{linkFrom === null ? '이을 장비 두 개를 누르세요' : '두 번째 장비를 누르세요'}</span>
              <button
                type="button"
                onClick={() => {
                  setLinkMode(false)
                  setLinkFrom(null)
                }}
              >
                그만
              </button>
            </div>
          )}
          {mapDevices.length === 0 && (
            <div className="map-empty">
              <Menu label="장비 추가" text="장비 추가" trigger={<Icon name="plus" />} items={addItems} />
            </div>
          )}
          <div className="map-legend" aria-label="범례">
            {legendStatuses(presentStatuses).map((status) => (
              <span key={status} className={`legend-item status-${status}`}>
                <StatusMark status={status} /> {STATUS_LABEL[status]}
              </span>
            ))}
          </div>
        </>
      )}
      </div>

      {selfSelected && (
        <SelfSheet
          key={windowsDevice?.id ?? 'self'}
          device={windowsDevice}
          measured={selfMeasured}
          onMeasuredChange={(on) => void setWindowsMeasured(on)}
          onChanged={onChanged}
          onClose={() => setSelected(null)}
        />
      )}
      {selectedDevice !== null && selectedDevice.kind !== 'windows' && (
        <DeviceSheet
          key={selectedDevice.id}
          device={selectedDevice}
          state={states[selectedDevice.id]}
          measured={measuredIds.has(selectedDevice.id)}
          active={active}
          devices={devices}
          onChanged={onChanged}
          onConnectionChanged={connectionChanged}
          onManualResult={outcomeFromManual}
          onMeasuredChange={(on) =>
            onChosenChange(on ? [...chosenIds.filter((id) => id !== selectedDevice.id), selectedDevice.id] : chosenIds.filter((id) => id !== selectedDevice.id))
          }
          onAskDelete={askDelete}
          fresh={freshId === selectedDevice.id}
          onNewMeasure={() => {
            onChosenChange([selectedDevice.id])
            setSelected(null)
            onOpenStart()
          }}
          onClose={() => {
            // 장비 추가나 복사로 막 만든 장비를 접속 정보 없이 닫으면 남기지 않는다. 복사본은 복사해 온 사용자 이름이 있어도 주소가 빈 것이면 빈 것이다.
            const copied = copiedId === selectedDevice.id
            if (freshId === selectedDevice.id && !selectedDevice.host && (copied || !selectedDevice.username)) {
              void api.deleteDevice(selectedDevice.id).then(onChanged, () => undefined)
            }
            setFreshId(null)
            setCopiedId(null)
            setSelected(null)
          }}
        />
      )}
      {confirmDevice !== null && (
        <ConfirmDialog
          title={`'${confirmDevice.name}' 삭제`}
          message="지난 측정 결과는 남습니다."
          confirmLabel="삭제"
          tone="danger"
          confirmAria={`${confirmDevice.name} 삭제`}
          onConfirm={() => void deleteDevice(confirmDevice)}
          onCancel={closeConfirm}
        />
      )}
    </div>
  )
}

// 맵의 장비 메뉴(우클릭, Shift+F10)
function DeviceMenuItems({
  onCopy,
  device,
  measured,
  onSettings,
  onCheck,
  onMeasured,
  onDelete,
}: {
  device: Device
  measured: boolean
  onCopy: () => void
  onSettings: () => void
  onCheck: () => void
  onMeasured: (on: boolean) => void
  onDelete: () => void
}) {
  return (
    <>
      <button type="button" role="menuitem" aria-label={`${device.name} 설정`} onClick={onSettings}>
        설정
      </button>
      <button type="button" role="menuitem" aria-label={`${device.name} 연결 확인`} onClick={onCheck}>
        연결 확인
      </button>
      <button type="button" role="menuitem" onClick={() => onMeasured(!measured)}>
        {measured ? '측정에서 빼기' : '측정에 넣기'}
      </button>
      <button type="button" role="menuitem" onClick={onCopy}>
        복사
      </button>
      <button type="button" role="menuitem" className="danger" aria-label={`${device.name} 삭제`} onClick={onDelete}>
        삭제
      </button>
    </>
  )
}

// 팝업. 이름, 주소, 종류, 상태, 마지막 확인과 이유, 측정 여부. 아이콘 위(또는 아래)에 놓고 맵 안에 둔다.
function MapPopup({
  device,
  status,
  state,
  anchor,
  box,
  measured,
}: {
  device: Device
  status: MapStatus
  state: CheckState | undefined
  anchor: { x: number; y: number; radius: number }
  box: { w: number; h: number }
  measured: boolean
}) {
  const place = popupPlacement(anchor, { w: 220, h: 130 }, box)
  const reason = state?.outcome && !state.outcome.ok ? state.outcome.reason : undefined
  return (
    <div id={`map-popup-${device.id}`} role="tooltip" className="map-popup" style={{ left: place.left, top: place.top }}>
      <strong>{device.name}</strong>
      <div>종류: {kindText(device)}</div>
      <div>주소: {hostText(device)}</div>
      <div>상태: {STATUS_LABEL[status]}</div>
      <div>마지막 확인: {checkedText(state)}</div>
      <div>{measured ? '측정함' : '측정하지 않음'}</div>
      {reason && <div className="popup-reason">이유: {reason}</div>}
    </div>
  )
}
