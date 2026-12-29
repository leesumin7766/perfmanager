// 장비 맵(프로젝트의 "맵" 탭). 가운데는 이 PC, 장비는 아이콘이다. 이름과 주소는 커서를 대면 나온다.
// 연결 상태는 아이콘 옆 기호와 선의 모양으로 보인다. 계산은 map.ts에 있고 여기서는 그리고 묶는다.

import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent } from 'react'
import { api, ApiError, CONNECTION_LOST, type Device, type DeviceLink } from '../api'
import { isConnectionError, messageOf } from '../errors'
import { useOnReconnect } from '../hooks'
import {
  DEVICE_DIAMETER,
  ICON_FILL,
  KIND_LABEL,
  NUDGE_PX,
  SELF_DIAMETER,
  STATUS_LABEL,
  checkAllMessage,
  checkedText,
  clampPixel,
  effectivePosition,
  prunePending,
  visibleNotice,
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
import { MapDetail } from './MapDetail'
import { MapList } from './MapList'

const MAP_HEIGHT = 460
const TICK_MS = 30_000 // 오래된 결과를 지우려고 이 간격으로 현재 시각을 다시 본다
const DEFAULT_WIDTH = 640
const MENU_WIDTH = 140
const MENU_HEIGHT = 64

type Notice = { text: string; error: boolean }
type Menu = { kind: 'device'; id: number; x: number; y: number } | { kind: 'link'; id: number; x: number; y: number }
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
  onOpenStart,
  onStatusChange,
}: {
  projectId: number
  devices: Device[]
  links: DeviceLink[]
  chosenIds: number[]
  onChosenChange: (ids: number[]) => void
  onChanged: () => void
  active: boolean // 이 탭이 보이는 중인지. 숨기면 자동 확인과 비밀번호를 멈춘다.
  resetSignal?: { ids: number[]; n: number } // 접속 정보가 바뀐 장비 번호들(다시 읽기에서 온다)
  onOpenStart: () => void // 측정 시작 칸을 연다
  onStatusChange?: (statuses: Partial<Record<number, MapStatus>>) => void // 장비마다 연결 상태(측정 시작 칸의 점에 쓴다)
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
  const [hoverId, setHoverId] = useState<number | null>(null)
  const [focusId, setFocusId] = useState<number | null>(null)
  const [dragging, setDragging] = useState<{ id: number; offX: number; offY: number; startX: number; startY: number; moved: boolean } | null>(null)
  // 끌거나 화살표로 옮긴 자리. 저장이 끝나 새 값이 와도 지우지 않는다. 저장에 실패했을 때만 지운다.
  const [pending, setPending] = useState<Record<number, Pending>>({})
  const [menu, setMenu] = useState<Menu | null>(null)
  const [linkMode, setLinkMode] = useState(false)
  const [listMode, setListMode] = useState(false)
  const [linkFrom, setLinkFrom] = useState<number | null>(null)
  const [notice, setNotice] = useState<Notice | null>(null)
  const [confirmId, setConfirmId] = useState<number | null>(null)
  const suppressClick = useRef(false)
  const cancelRef = useRef<HTMLButtonElement>(null)
  const confirmReturnRef = useRef<HTMLElement | null>(null)
  // 저장 순서: 한 장비의 저장은 차례로 보낸다. 마지막으로 원하는 자리만 보낸다.
  const wanted = useRef<Record<number, Point>>({})
  const sending = useRef<Set<number>>(new Set())

  // 내 PC(Windows)는 가운데 단추 하나로만 그린다. 목록에는 있지만 맵의 장비 아이콘으로는 그리지 않는다.
  const windowsDevice = devices.find((device) => device.kind === 'windows') ?? null
  const mapDevices = useMemo(() => devices.filter((device) => device.kind !== 'windows'), [devices])
  const stored = useMemo(() => positionsOf(mapDevices, size), [mapDevices, size])
  const byId = useMemo(() => new Map(devices.map((device) => [device.id, device])), [devices])
  // 장비마다 연결 상태를 부모에게 알린다(측정 시작 칸의 점에 쓴다). 바뀐 때만 알린다.
  const lastStatusKey = useRef('')
  useEffect(() => {
    const next: Partial<Record<number, MapStatus>> = {}
    for (const device of devices) {
      next[device.id] = statusOf(device, states[device.id], now)
    }
    const key = JSON.stringify(next)
    if (key !== lastStatusKey.current) {
      lastStatusKey.current = key
      onStatusChange?.(next)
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
    if (!active || !visible) {
      return
    }
    for (const id of nextChecks(mapDevices, statesRef.current, now, forcedSince)) {
      const device = byId.get(id)
      if (device) {
        runCheck(device)
      }
    }
    // runCheck는 최신 상태를 ref로 읽으므로 의존성에 넣지 않는다.
  }, [active, visible, mapDevices, now, states, forcedSince, byId])

  // 접속 정보가 바뀐 장비는 이전 결과를 지운다. 늦게 온 결과는 번호가 달라 버려진다.
  function connectionChanged(id: number) {
    place(resetCheck(statesRef.current, id))
  }

  // 장비 아래 칸의 수동 확인 결과
  function outcomeFromManual(id: number, ok: boolean, reason?: string, fingerprintNeeded?: boolean) {
    place(setOutcome(statesRef.current, id, { ok, at: Date.now(), reason, fingerprintNeeded }))
  }

  function checkAll() {
    const keyedCount = mapDevices.filter((device) => device.kind === 'linux' && !needsSetup(device) && !usesPassword(device)).length
    const passwordCount = passwordDevices(mapDevices.filter((device) => usesPassword(device))).length
    if (keyedCount > 0) {
      setForcedSince(Date.now())
    }
    setNotice({ text: checkAllMessage(keyedCount, passwordCount), error: false })
  }

  function showNotice(text: string | null, error = true) {
    setNotice(text === null ? null : { text, error })
  }

  function closeMenu() {
    setMenu(null)
    returnFocusRef.current?.focus()
  }

  async function addDevice(kind: 'linux' | 'vm') {
    const known = mapDevices.map((device) => ratioOf(device.id))
    const spot = freeSpot(known, size)
    const name = nextName(kind === 'vm' ? 'VM' : 'Linux', devices.map((device) => device.name))
    try {
      const created = await api.createDevice(projectId, { name, kind: 'linux', is_vm: kind === 'vm', map_x: spot.x, map_y: spot.y })
      setSelected(created.id)
      showNotice(null)
      onChanged()
    } catch (caught) {
      showNotice(isConnectionError(caught) ? null : messageOf(caught))
    }
  }

  function closeConfirm() {
    setConfirmId(null)
    showNotice(null)
    confirmReturnRef.current?.focus()
  }

  // 내 PC를 측정에 넣거나 뺀다. 맵 가운데 설정과 목록이 이 함수를 같이 쓴다. 등록되어 있지 않으면 켤 때 등록한다.
  async function setWindowsMeasured(on: boolean) {
    if (windowsDevice) {
      onChosenChange(on ? [...chosenIds, windowsDevice.id] : chosenIds.filter((id) => id !== windowsDevice.id))
      return
    }
    if (!on) {
      return
    }
    try {
      const created = await api.createDevice(projectId, { name: '내 PC', kind: 'windows' })
      showNotice(null)
      onChanged()
      onChosenChange([...chosenIds, created.id])
    } catch (caught) {
      showNotice(isConnectionError(caught) ? null : messageOf(caught))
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
      showNotice(null)
      onChanged()
    } catch (caught) {
      showNotice(isConnectionError(caught) ? null : messageOf(caught))
    }
  }

  // 접속 정보가 없는 장비는 바로 지우고, 있으면 화면 안에서 한 번 묻는다(브라우저의 확인 창은 쓰지 않는다).
  function askDelete(device: Device) {
    setMenu(null)
    if (needsSetup(device)) {
      void deleteDevice(device)
      return
    }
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
      showNotice(isConnectionError(caught) ? null : messageOf(caught))
    }
  }

  async function saveLink(a: number, b: number) {
    setLinkMode(false)
    setLinkFrom(null)
    try {
      await api.createLink(projectId, a, b)
      showNotice(null)
      onChanged()
    } catch (caught) {
      showNotice(isConnectionError(caught) ? null : messageOf(caught))
    }
  }

  function chooseNode(id: number) {
    if (linkMode) {
      const device = byId.get(id)
      if (device?.kind === 'windows') {
        showNotice('내 PC와는 선을 이을 수 없습니다.')
        return
      }
      if (linkFrom === null) {
        setLinkFrom(id)
        showNotice('두 번째 장비를 누르세요. Esc를 누르면 그만둡니다.', false)
        return
      }
      if (linkFrom === id) {
        setLinkFrom(null)
        showNotice('첫 번째 장비를 다시 고르세요.', false)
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
        showNotice(isConnectionError(caught) ? null : `위치를 저장하지 못했습니다. ${messageOf(caught)}`)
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
      return // 내 PC에는 메뉴가 없다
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

  // Esc는 항상 듣는다: 확인 질문 → 메뉴 → 선 잇기 순서로 그만둔다.
  useEffect(() => {
    function onKey(event: globalThis.KeyboardEvent) {
      if (event.key !== 'Escape') {
        return
      }
      if (confirmDevice) {
        closeConfirm()
        return
      }
      if (menu) {
        closeMenu()
        return
      }
      if (linkMode) {
        setLinkMode(false)
        setLinkFrom(null)
        showNotice(null)
      }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  })

  // 삭제 질문이 열리면 초점은 "취소"에 둔다(실수로 Enter를 눌러도 지워지지 않게).
  useEffect(() => {
    if (confirmId !== null) {
      cancelRef.current?.focus()
    }
  }, [confirmId])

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
  const menuPlace = menu
    ? { left: Math.max(0, Math.min(menu.x, size.w - MENU_WIDTH)), top: Math.max(0, Math.min(menu.y, size.h - MENU_HEIGHT)) }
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

  const selectedDevice = typeof selected === 'number' ? byId.get(selected) ?? null : null
  const selfSelected = selected === 'self' || selectedDevice?.kind === 'windows'
  const selfMeasured = windowsDevice !== null && measuredIds.has(windowsDevice.id)

  return (
    <div className="map-view">
      <div className="map-toolbar" role="toolbar" aria-label="맵 조작">
        <button type="button" onClick={() => void addDevice('linux')}>
          Linux 추가
        </button>
        <button type="button" onClick={() => void addDevice('vm')}>
          VM 추가
        </button>
        <button
          type="button"
          aria-pressed={linkMode}
          onClick={() => {
            setLinkMode(!linkMode)
            setLinkFrom(null)
            showNotice(linkMode ? null : '두 장비를 차례로 누르세요. Esc를 누르면 그만둡니다.', false)
          }}
        >
          선 잇기
        </button>
        <button type="button" onClick={checkAll}>
          모두 연결 확인
        </button>
        <button type="button" aria-pressed={listMode} onClick={() => setListMode(!listMode)}>
          목록으로 보기
        </button>
      </div>

      {/* 알림 자리는 항상 같은 높이다. 삭제를 묻는 동안은 질문만 보인다. */}
      {(() => {
        const shown = visibleNotice<Notice>(
          confirmDevice ? { text: `'${confirmDevice.name}' 장비를 삭제할까요? 지난 측정 결과는 남습니다.`, error: false } : null,
          notice,
        )
        return (
          <div className="map-notice" role={shown?.value.error ? 'alert' : 'status'}>
            {shown?.value.text}
            {shown?.kind === 'question' && confirmDevice && (
              <span className="map-notice-actions">
                <button type="button" aria-label={`${confirmDevice.name} 삭제`} onClick={() => void deleteDevice(confirmDevice)}>
                  삭제
                </button>
                <button type="button" ref={cancelRef} aria-label={`${confirmDevice.name} 삭제 취소`} onClick={closeConfirm}>
                  취소
                </button>
              </span>
            )}
          </div>
        )
      })()}

      {listMode && (
        <MapList
          devices={devices}
          links={links}
          states={states}
          now={now}
          chosenIds={chosenIds}
          onChosenChange={onChosenChange}
          windowsDevice={windowsDevice}
          onWindowsMeasured={(on) => void setWindowsMeasured(on)}
          onSettings={(id) => {
            // 목록은 그대로 두고, 아래 설정 칸으로 초점을 옮긴다
            setSelected(id)
            window.setTimeout(() => document.getElementById('map-settings')?.focus(), 0)
          }}
          onDelete={(device) => void deleteDevice(device)}
          onRemoveLink={(id) => void removeLink(id)}
          onSaveLink={(a, b) => void saveLink(a, b)}
        />
      )}

      <div
        ref={boxRef}
        hidden={listMode}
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
          aria-label={`내 PC${windowsDevice ? ` (${windowsDevice.name})` : ''}, 이 PC, Windows, ${selfMeasured ? '측정함' : '측정하지 않음'}`}
          aria-pressed={selfSelected}
          onMouseEnter={() => setHoverId(windowsDevice?.id ?? -1)}
          onMouseLeave={() => setHoverId(null)}
          onFocus={() => setFocusId(windowsDevice?.id ?? -1)}
          onBlur={() => setFocusId(null)}
          onClick={() => {
            if (windowsDevice) {
              setSelected(windowsDevice.id)
            } else {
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
          const label = `${device.name}, ${KIND_LABEL[kind]}, ${STATUS_LABEL[status]}, ${measured ? '측정함' : '측정하지 않음'}`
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
        {!popupDevice && (hoverId === -1 || focusId === -1) && windowsDevice && (
          <div className="map-popup" role="tooltip" style={{ left: center.x - 110, top: center.y - selfRadius - 110 }}>
            <strong>{windowsDevice.name}</strong>
            <div>종류: Windows</div>
            <div>주소: 이 PC</div>
            <div>{selfMeasured ? '측정함' : '측정하지 않음'}</div>
          </div>
        )}

        {menu && menuPlace && (
          <div ref={menuRef} className="map-menu" role="menu" style={{ left: menuPlace.left, top: menuPlace.top }} onKeyDown={onMenuKey}>
            {menu.kind === 'device' && byId.get(menu.id) && (
              <button type="button" role="menuitem" onClick={() => askDelete(byId.get(menu.id) as Device)}>
                삭제
              </button>
            )}
            {menu.kind === 'link' && (
              <button type="button" role="menuitem" onClick={() => void removeLink(menu.id)}>
                선 삭제
              </button>
            )}
          </div>
        )}
      </div>

      {!listMode && (
        <>
        <div className="map-legend" aria-label="범례">
          <span className="legend-item status-connected"><StatusMark status="connected" /> 연결됨</span>
          <span className="legend-item status-not_connected"><StatusMark status="not_connected" /> 연결 안 됨</span>
          <span className="legend-item status-unchecked"><StatusMark status="unchecked" /> 확인 전</span>
          <span className="legend-item status-needs_setup"><StatusMark status="needs_setup" /> 설정 필요</span>
          <span className="legend-item status-checking"><StatusMark status="checking" /> 확인하는 중</span>
        </div>
        <p className="note">선: 연결됨은 초록 실선, 연결 안 됨은 빨간 점선, 확인 전이나 설정 필요는 점선입니다.</p>
        </>
      )}


      <div id="map-settings" tabIndex={-1} className="map-settings">
        <MapDetail
          key={String(selected)}
          selected={selectedDevice}
          selfSelected={selfSelected}
          windowsDevice={windowsDevice}
          status={selectedDevice ? statusOf(selectedDevice, states[selectedDevice.id], now) : null}
          state={selectedDevice ? states[selectedDevice.id] : undefined}
          measured={selectedDevice ? measuredIds.has(selectedDevice.id) : false}
          active={active}
          chosenIds={chosenIds}
          onChosenChange={onChosenChange}
          devices={devices}
          onChanged={onChanged}
          onNotice={(text) => showNotice(text)}
          onConnectionChanged={connectionChanged}
          onManualResult={outcomeFromManual}
          onWindowsMeasured={(on) => void setWindowsMeasured(on)}
        />
      </div>

      <div className="page-actions">
        <button type="button" className="primary" onClick={onOpenStart}>
          측정 시작
        </button>
      </div>
    </div>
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
  const kind = mapKindOf(device)
  return (
    <div id={`map-popup-${device.id}`} role="tooltip" className="map-popup" style={{ left: place.left, top: place.top }}>
      <strong>{device.name}</strong>
      <div>종류: {KIND_LABEL[kind]}</div>
      <div>주소: {hostText(device)}</div>
      <div>상태: {STATUS_LABEL[status]}</div>
      <div>마지막 확인: {checkedText(state)}</div>
      <div>{measured ? '측정함' : '측정하지 않음'}</div>
      {reason && <div className="popup-reason">이유: {reason}</div>}
    </div>
  )
}
