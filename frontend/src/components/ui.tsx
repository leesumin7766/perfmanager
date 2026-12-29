// 28단계 공통 부품. 화면은 이 부품만 쓴다. 모양은 index.css의 클래스로 주고, 색과 style은 직접 쓰지 않는다
// (메뉴와 설명 풍선의 위치처럼 계산한 값만 예외). 설명 문장은 늘 보이게 두지 않고 Tip이나 도움말에 둔다.

import { useEffect, useId, useLayoutEffect, useRef, useState, useSyncExternalStore, type KeyboardEvent, type ReactNode } from 'react'
import { useHelp } from './helpContext'
import { currentToasts, subscribeToasts } from './toastStore'
import { nextTabIndex } from '../ui'

// ---- 아이콘 ----

export type IconName =
  | 'close' | 'help' | 'more' | 'alert' | 'info' | 'check' | 'trash' | 'plus' | 'copy'
  | 'search' | 'chevron' | 'server' | 'pc' | 'vm' | 'link' | 'refresh' | 'play' | 'stop'
  | 'arrow-left' | 'arrow-right' | 'logo' | 'chat' | 'load' | 'swap' | 'laptop'

// 24×24 선 아이콘. 경로는 이 파일에서만 쓴다.
const ICON_PATHS: Record<IconName, string[]> = {
  close: ['M6 6l12 12M18 6L6 18'],
  help: ['M12 21a9 9 0 100-18 9 9 0 000 18z', 'M9.5 9.5a2.5 2.5 0 115 .5c0 1.5-2.5 2-2.5 3.5', 'M12 17h0'],
  more: ['M5 12h0M12 12h0M19 12h0'],
  alert: ['M12 3l10 18H2L12 3z', 'M12 10v4', 'M12 17h0'],
  info: ['M12 21a9 9 0 100-18 9 9 0 000 18z', 'M12 11v5', 'M12 8h0'],
  check: ['M5 12.5l4.5 4.5L19 7.5'],
  trash: ['M4 7h16', 'M9 7V4h6v3', 'M6 7l1 13h10l1-13'],
  plus: ['M12 5v14M5 12h14'],
  copy: ['M9 9h10v10H9z', 'M5 15V5h10'],
  search: ['M11 4a7 7 0 100 14 7 7 0 000-14z', 'M20 20l-4-4'],
  chevron: ['M6 9l6 6 6-6'],
  server: ['M4 5h16v6H4z', 'M4 13h16v6H4z', 'M8 8h0', 'M8 16h0'],
  pc: ['M4 5h16v11H4z', 'M9 20h6', 'M12 16v4'],
  laptop: ['M6 6h12v9H6z', 'M3 18h18'],
  vm: ['M3 6h18v12H3z', 'M7 10h4', 'M7 14h10'],
  link: ['M10 14a4 4 0 005.7 0l3-3a4 4 0 00-5.7-5.7l-1 1', 'M14 10a4 4 0 00-5.7 0l-3 3a4 4 0 005.7 5.7l1-1'],
  refresh: ['M20 11a8 8 0 10-2.3 5.7', 'M20 4v7h-7'],
  play: ['M7 5v14l12-7z'],
  stop: ['M7 7h10v10H7z'],
  'arrow-left': ['M15 6l-6 6 6 6'],
  'arrow-right': ['M9 6l6 6-6 6'],
  swap: ['M4 8h15M15 4l4 4-4 4', 'M20 16H5M9 12l-4 4 4 4'],
  chat: ['M4 5h16v11H9l-5 4z', 'M8 9h8M8 12h5'],
  load: ['M13 3L5 14h6l-1 7 8-11h-6l1-7z'],
  logo: ['M3 17l5-6 4 3 5-8 4 5', 'M3 21h18'],
}

// 장식용 아이콘이다. 뜻은 옆의 글자나 단추의 aria-label이 맡는다.
export function Icon({ name }: { name: IconName }) {
  return (
    <svg className={name === 'more' ? 'icon dots' : 'icon'} viewBox="0 0 24 24" aria-hidden="true" focusable="false">
      {ICON_PATHS[name].map((path) => (
        <path key={path} d={path} />
      ))}
    </svg>
  )
}

// ---- 대화 상자와 옆 칸 ----

type ModalProps = {
  title: string
  tag?: ReactNode // 제목 옆의 이름표(예: VM)
  onClose: () => void
  children: ReactNode
  footer?: ReactNode
  className: string
  backdropClose: boolean
  helpTopic?: string
}

// Dialog와 Sheet의 공통 골격. 열면 초점은 열었던 단추로 돌아간다. Esc는 닫는다.
// 대화 상자 안에서 data-autofocus가 붙은 칸이 처음 초점을 받는다.
function Modal({ title, tag, onClose, children, footer, className, backdropClose, helpTopic }: ModalProps) {
  const ref = useRef<HTMLDialogElement>(null)
  const titleId = useId()
  const { open: openHelp } = useHelp()
  const pressedOutside = useRef(false) // 안에서 누르기 시작해 밖에서 뗀 것(글자를 끌어 고르기)은 닫기로 보지 않는다

  useEffect(() => {
    const dialog = ref.current
    if (!dialog) {
      return undefined
    }
    const opener = document.activeElement
    if (!dialog.open) {
      dialog.showModal()
    }
    dialog.querySelector<HTMLElement>('[data-autofocus]')?.focus()
    return () => {
      if (opener instanceof HTMLElement && opener.isConnected) {
        opener.focus()
      }
    }
  }, [])

  return (
    <dialog
      ref={ref}
      className={className}
      aria-labelledby={titleId}
      onCancel={(event) => {
        event.preventDefault() // 닫는 일은 onClose가 맡는다(상태가 함께 바뀐다)
        onClose()
      }}
      onPointerDown={(event) => {
        pressedOutside.current = event.target === event.currentTarget
      }}
      onClick={
        backdropClose
          ? (event) => {
              // 바깥(상자 밖의 빈 곳)을 누르면 닫는다. 상자 안의 누름은 target이 안쪽 요소라 닫지 않는다.
              if (event.target === event.currentTarget && pressedOutside.current) {
                onClose()
              }
            }
          : undefined
      }
    >
      <div className="panel">
        <header className="panel-head">
          <h2 id={titleId}>
            {title}{' '}
            {tag !== undefined && <span className="title-tag">{tag}</span>}
          </h2>
          <div className="row">
            {helpTopic !== undefined && (
              <button type="button" className="icon-only ghost" aria-label="도움말" title="도움말" onClick={() => openHelp(helpTopic)}>
                <Icon name="help" />
              </button>
            )}
            <button type="button" className="icon-only ghost" aria-label="닫기" title="닫기" onClick={onClose}>
              <Icon name="close" />
            </button>
          </div>
        </header>
        <div className="panel-body">{children}</div>
        {footer !== undefined && <footer className="panel-foot">{footer}</footer>}
      </div>
    </dialog>
  )
}

// 가운데 대화 상자. 바깥을 누르면 닫힌다.
export function Dialog({ title, onClose, children, footer }: { title: string; onClose: () => void; children: ReactNode; footer?: ReactNode }) {
  return (
    <Modal title={title} onClose={onClose} footer={footer} className="dialog" backdropClose>
      {children}
    </Modal>
  )
}

// 오른쪽 옆 칸. 입력이 든 채 날아가지 않게 바깥을 눌러도 닫히지 않는다. Esc와 닫기 단추로만 닫는다.
// helpTopic을 주면 머리에 도움말 단추를 둔다.
export function Sheet({
  title,
  tag,
  onClose,
  children,
  footer,
  wide = false,
  helpTopic,
}: {
  title: string
  tag?: ReactNode
  onClose: () => void
  children: ReactNode
  footer?: ReactNode
  wide?: boolean
  helpTopic?: string
}) {
  return (
    <Modal title={title} tag={tag} onClose={onClose} footer={footer} className={wide ? 'sheet wide' : 'sheet'} backdropClose={false} helpTopic={helpTopic}>
      {children}
    </Modal>
  )
}

// 되돌릴 수 없는 일 앞의 확인. 처음 초점은 취소다.
export function ConfirmDialog({
  title,
  message,
  confirmLabel,
  tone = 'primary',
  confirmAria,
  busy = false,
  onConfirm,
  onCancel,
}: {
  title: string
  message: string
  confirmLabel: string
  tone?: 'primary' | 'danger'
  confirmAria?: string
  busy?: boolean // 처리하는 동안 두 번 누르지 못하게 한다
  onConfirm: () => void
  onCancel: () => void
}) {
  return (
    <Dialog
      title={title}
      onClose={onCancel}
      footer={
        <>
          <button type="button" data-autofocus onClick={onCancel}>
            취소
          </button>
          <button type="button" className={tone === 'danger' ? 'danger-solid' : 'primary'} aria-label={confirmAria} disabled={busy} onClick={onConfirm}>
            {confirmLabel}
          </button>
        </>
      }
    >
      <p>{message}</p>
    </Dialog>
  )
}

// ---- ⋯ 메뉴 ----

type MenuItem = { label: string; ariaLabel?: string; onSelect: () => void; danger?: boolean; disabled?: boolean }

// 단추를 누르면 목록이 뜬다. 위아래 화살표, Home, End로 옮기고, Esc나 바깥을 누르면 닫는다.
// 화면 끝에서 안으로 들어오고, 스크롤하면 닫는다(fixed 위치).
// text가 있으면 글자가 있는 단추(예: "장비 추가")이고, 없으면 ⋯ 같은 아이콘 단추다.
export function Menu({
  label,
  trigger,
  text,
  primary = false,
  disabled = false,
  items,
}: {
  label: string
  trigger: ReactNode
  text?: string
  primary?: boolean
  disabled?: boolean
  items: MenuItem[]
}) {
  const [open, setOpen] = useState(false)
  const buttonRef = useRef<HTMLButtonElement>(null)
  const menuRef = useRef<HTMLDivElement>(null)
  const menuId = useId()

  // 열린 뒤 위치를 맞춘다: 단추 아래 오른쪽 맞춤, 화면 밖이면 안으로, 아래가 모자라면 위로
  useLayoutEffect(() => {
    const button = buttonRef.current
    const menu = menuRef.current
    if (!open || !button || !menu) {
      return
    }
    const b = button.getBoundingClientRect()
    const m = menu.getBoundingClientRect()
    const left = Math.max(8, Math.min(b.right - m.width, window.innerWidth - m.width - 8))
    let top = b.bottom + 4
    if (top + m.height > window.innerHeight - 8) {
      top = Math.max(8, b.top - m.height - 4)
    }
    menu.style.left = `${left}px`
    menu.style.top = `${top}px`
    menu.querySelector<HTMLButtonElement>('[role="menuitem"]:not(:disabled)')?.focus()
  }, [open])

  // 바깥을 누르거나 스크롤하면 닫는다(초점은 옮기지 않는다)
  useEffect(() => {
    if (!open) {
      return undefined
    }
    const onPointer = (event: PointerEvent) => {
      const target = event.target as Node
      if (!menuRef.current?.contains(target) && !buttonRef.current?.contains(target)) {
        setOpen(false)
      }
    }
    const onScroll = () => setOpen(false)
    document.addEventListener('pointerdown', onPointer)
    window.addEventListener('scroll', onScroll, true)
    return () => {
      document.removeEventListener('pointerdown', onPointer)
      window.removeEventListener('scroll', onScroll, true)
    }
  }, [open])

  function close() {
    setOpen(false)
    buttonRef.current?.focus()
  }

  function onMenuKey(event: KeyboardEvent<HTMLDivElement>) {
    const enabled = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="menuitem"]:not(:disabled)'))
    const at = enabled.indexOf(document.activeElement as HTMLButtonElement)
    if (event.key === 'Escape') {
      event.preventDefault()
      event.stopPropagation()
      close()
    } else if (event.key === 'Tab') {
      setOpen(false)
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp' || event.key === 'Home' || event.key === 'End') {
      event.preventDefault()
      if (enabled.length === 0) {
        return
      }
      const next = event.key === 'Home' ? 0 : event.key === 'End' ? enabled.length - 1 : nextTabIndex(enabled.length, at, event.key === 'ArrowDown' ? 'ArrowRight' : 'ArrowLeft')
      enabled[next]?.focus()
    }
  }

  return (
    <>
      <button
        type="button"
        ref={buttonRef}
        className={text === undefined ? 'icon-only ghost' : primary ? 'primary' : undefined}
        aria-label={label}
        title={text === undefined ? label : undefined}
        disabled={disabled}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        onClick={() => setOpen((value) => !value)}
      >
        {trigger}
        {text}
      </button>
      {open && (
        <div id={menuId} ref={menuRef} role="menu" aria-label={label} className="menu" onKeyDown={onMenuKey}>
          {items.map((item) => (
            <button
              key={item.label}
              type="button"
              role="menuitem"
              aria-label={item.ariaLabel}
              className={item.danger ? 'danger' : undefined}
              disabled={item.disabled}
              onClick={() => {
                setOpen(false)
                buttonRef.current?.focus()
                item.onSelect()
              }}
            >
              {item.label}
            </button>
          ))}
        </div>
      )}
    </>
  )
}

// ---- 설명 풍선 ----

// (?) 단추. 누르거나 초점이 가거나 마우스가 올라가면 설명이 열린다. Esc는 설명만 닫고, 바깥 대화 상자는 닫지 않는다.
export function Tip({ label, children }: { label: string; children: ReactNode }) {
  const [open, setOpen] = useState(false)
  const buttonRef = useRef<HTMLButtonElement>(null)
  const popRef = useRef<HTMLSpanElement>(null)
  const popId = useId()

  useLayoutEffect(() => {
    const button = buttonRef.current
    const pop = popRef.current
    if (!open || !button || !pop) {
      return
    }
    const b = button.getBoundingClientRect()
    const p = pop.getBoundingClientRect()
    pop.style.left = `${Math.max(8, Math.min(b.left + b.width / 2 - p.width / 2, window.innerWidth - p.width - 8))}px`
    pop.style.top = `${b.bottom + 6}px`
  }, [open])

  return (
    <span className="tip">
      <button
        type="button"
        ref={buttonRef}
        aria-label={`${label} 설명`}
        aria-describedby={popId}
        aria-expanded={open}
        onClick={() => setOpen(true)} // 초점이나 마우스로 이미 열린 뒤에 눌러도 닫히지 않는다
        onFocus={() => setOpen(true)}
        onBlur={() => setOpen(false)}
        onMouseEnter={() => setOpen(true)}
        onMouseLeave={() => setOpen(false)}
        onKeyDown={(event) => {
          if (event.key === 'Escape' && open) {
            event.preventDefault()
            event.stopPropagation() // 바깥 대화 상자가 함께 닫히지 않게 한다
            setOpen(false)
          }
        }}
      >
        <Icon name="info" />
      </button>
      <span id={popId} ref={popRef} role="tooltip" className="tip-pop" hidden={!open}>
        {children}
      </span>
    </span>
  )
}

// ---- 칸 ----

type FieldControl = { id: string; 'aria-describedby'?: string; 'aria-invalid'?: boolean }

// 이름표, (선택) 표시, (?) 설명, 입력, 오류. 오류는 입력과 aria-describedby, aria-invalid로 묶인다.
export function Field({
  label,
  optional = false,
  tip,
  error,
  name,
  children,
}: {
  label: string
  name?: string // 오류가 났을 때 초점을 옮길 칸을 찾는 이름(data-field)
  optional?: boolean
  tip?: string
  error?: string | null
  children: (control: FieldControl) => ReactNode
}) {
  const id = useId()
  const errorId = useId()
  return (
    <div className="field" data-field={name}>
      <div className="label">
        <label htmlFor={id}>{label}</label>
        {optional && <span className="optional">(선택)</span>}
        {tip !== undefined && <Tip label={label}>{tip}</Tip>}
      </div>
      {children({
        id,
        'aria-describedby': error ? errorId : undefined,
        'aria-invalid': error ? true : undefined,
      })}
      {error && (
        <p id={errorId} role="alert" className="field-error">
          {error}
        </p>
      )}
    </div>
  )
}

// 고르기(둘에서 넷): 라디오 단추를 묶어 보인다. 이름은 label로 읽힌다.
export function Segmented<T extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string
  value: T
  options: { value: T; label: string }[]
  onChange: (value: T) => void
}) {
  const name = useId()
  return (
    <div role="radiogroup" aria-label={label} className="segmented">
      {options.map((option) => (
        <label key={option.value}>
          <input type="radio" name={name} value={option.value} checked={option.value === value} onChange={() => onChange(option.value)} />
          <span>{option.label}</span>
        </label>
      ))}
    </div>
  )
}

// ---- 상태 ----

type Tone = 'ok' | 'bad' | 'warn' | 'busy'

// 상태 글자. 색과 함께 글자를 보인다.
export function Badge({ tone, children }: { tone?: Tone; children: ReactNode }) {
  return <span className={tone ? `badge ${tone}` : 'badge'}>{children}</span>
}

// 점과 글자. 점은 색만 쓰므로 글자가 뜻을 맡는다.
export function StateDot({ tone, live = false, children }: { tone?: Tone | 'idle' | 'hollow'; live?: boolean; children: ReactNode }) {
  const classes = ['dot', tone && tone !== 'idle' ? tone : '', live ? 'live' : ''].filter(Boolean).join(' ')
  return (
    <span className="state">
      <span className={classes} aria-hidden="true" />
      {children}
    </span>
  )
}

// ---- 알림, 빈 화면, 기다림 ----

// 문제가 생겼거나 사용자가 정해야 할 때만 쓴다. bad는 바로 읽히는 alert, 나머지는 status다.
export function Alert({
  tone = 'info',
  title,
  children,
  actions,
}: {
  tone?: 'bad' | 'warn' | 'info'
  title: string
  children?: ReactNode
  actions?: ReactNode
}) {
  return (
    <div className={`alert ${tone}`} role={tone === 'bad' ? 'alert' : 'status'}>
      <Icon name={tone === 'info' ? 'info' : 'alert'} />
      <div className="body">
        <strong>{title}</strong>
        {children}
        {actions !== undefined && <div className="row">{actions}</div>}
      </div>
    </div>
  )
}

// 빈 화면: 아이콘, 짧은 제목, 단추 하나.
export function Empty({
  icon = 'info',
  title,
  action,
}: {
  icon?: IconName
  title: string
  action?: { label: string; onClick: () => void; primary?: boolean }
}) {
  return (
    <div className="empty">
      <Icon name={icon} />
      <strong>{title}</strong>
      {action !== undefined && (
        <button type="button" className={action.primary ? 'primary' : undefined} onClick={action.onClick}>
          {action.label}
        </button>
      )}
    </div>
  )
}

// 불러오는 동안의 자리. 읽는 사람에게는 "불러오는 중"으로 읽힌다.
export function Skeleton({ lines = 3 }: { lines?: number }) {
  return (
    <div className="stack" role="status" aria-busy="true">
      <span className="sr-only">불러오는 중</span>
      {Array.from({ length: lines }, (_, index) => (
        <div key={index} className="skeleton" />
      ))}
    </div>
  )
}

// ---- 탭 ----

// 탭 묶음. 키보드는 좌우 화살표, Home, End로 옮긴다(nextTabIndex). 내용은 호출한 쪽이 panel-<id>로 둔다.
export function Tabs<T extends string>({
  label,
  tabs,
  value,
  onChange,
}: {
  label: string
  tabs: { id: T; label: string; count?: number; problem?: string }[] // problem은 붉은 점과 함께 보이는 짧은 글자
  value: T
  onChange: (id: T) => void
}) {
  const refs = useRef<(HTMLButtonElement | null)[]>([])

  function onKey(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) {
      return
    }
    event.preventDefault()
    const next = nextTabIndex(tabs.length, index, event.key)
    onChange(tabs[next].id)
    refs.current[next]?.focus()
  }

  return (
    <div role="tablist" aria-label={label} className="tabs">
      {tabs.map((tab, index) => (
        <button
          key={tab.id}
          type="button"
          ref={(element) => {
            refs.current[index] = element
          }}
          role="tab"
          id={`tab-${tab.id}`}
          className="tab"
          aria-selected={tab.id === value}
          aria-controls={`panel-${tab.id}`}
          tabIndex={tab.id === value ? 0 : -1}
          onClick={() => onChange(tab.id)}
          onKeyDown={(event) => onKey(event, index)}
        >
          {tab.label}
          {tab.count !== undefined && <span className="count"> {tab.count}</span>}
          {tab.problem !== undefined && (
            <span className="count">
              {' '}
              <span className="dot bad" aria-hidden="true" /> {tab.problem}
            </span>
          )}
        </button>
      ))}
    </div>
  )
}

// ---- 잠깐 뜨는 결과 ----

// 화면 오른쪽 아래의 결과 줄. Shell이 한 번 둔다.
export function Toasts() {
  const list = useSyncExternalStore(subscribeToasts, currentToasts, currentToasts)
  const boxRef = useRef<HTMLDivElement>(null)
  // 시트나 대화 상자가 열려 있어도 그 위에 보이도록, 알림이 바뀔 때마다 맨 위층에 다시 올린다
  useLayoutEffect(() => {
    const box = boxRef.current
    if (box?.matches(':popover-open')) {
      box.hidePopover()
    }
    if (list.length > 0) {
      box?.showPopover()
    }
  }, [list])
  return (
    <div className="toasts" ref={boxRef} popover="manual">
      {list.map((item) => (
        <div key={item.id} className={item.tone === 'bad' ? 'toast bad' : 'toast'} role={item.tone === 'bad' ? 'alert' : 'status'}>
          {item.text}
        </div>
      ))}
    </div>
  )
}
