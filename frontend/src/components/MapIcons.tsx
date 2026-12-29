// 맵의 아이콘과 상태 기호. 모두 코드에 직접 그린 SVG다. 외부 그림을 쓰지 않는다.
// 아이콘은 원의 4분의 3을 채우도록 viewBox 24x24 안에 그린다.

import type { MapKind, MapStatus } from '../map'


export function KindIcon({ kind }: { kind: MapKind }) {
  if (kind === 'windows') {
    // 네모 네 칸
    return (
      <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
        <rect x="3" y="3" width="8" height="8" rx="1" />
        <rect x="13" y="3" width="8" height="8" rx="1" />
        <rect x="3" y="13" width="8" height="8" rx="1" />
        <rect x="13" y="13" width="8" height="8" rx="1" />
      </svg>
    )
  }
  if (kind === 'vm') {
    // 겹친 네모 두 개
    return (
      <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
        <rect x="6" y="3" width="13" height="10" rx="1.5" fill="none" stroke="currentColor" strokeWidth="2" />
        <rect x="3" y="9" width="13" height="10" rx="1.5" />
      </svg>
    )
  }
  if (kind === 'mac') {
    // 노트북: 화면과 받침
    return (
      <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
        <rect x="5" y="4" width="14" height="11" rx="1.2" fill="none" stroke="currentColor" strokeWidth="2" />
        <path d="M2.5 17.5 H21.5 L20 20 H4 Z" />
      </svg>
    )
  }
  // 펭귄: 몸통, 배, 눈, 부리, 발
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
      <ellipse cx="12" cy="12.5" rx="7" ry="9" />
      <ellipse cx="12" cy="14.5" rx="4.2" ry="6.2" fill="#ffffff" />
      <circle cx="9.6" cy="8.6" r="1.4" fill="#ffffff" />
      <circle cx="14.4" cy="8.6" r="1.4" fill="#ffffff" />
      <circle cx="9.8" cy="8.8" r="0.6" />
      <circle cx="14.2" cy="8.8" r="0.6" />
      <path d="M10.4 11.2 L13.6 11.2 L12 13.2 Z" fill="#f2a500" />
      <path d="M7.6 21 L10.2 21 L10.2 22.6 L7.4 22.6 Z" fill="#f2a500" />
      <path d="M13.8 21 L16.4 21 L16.6 22.6 L13.8 22.6 Z" fill="#f2a500" />
    </svg>
  )
}

// 상태 기호. 색과 함께 모양으로도 구분한다.
export function StatusMark({ status }: { status: MapStatus }) {
  const common = { viewBox: '0 0 16 16', 'aria-hidden': true, focusable: false } as const
  switch (status) {
    case 'connected':
      return (
        <svg {...common}>
          <path d="M3.5 8.5 L6.5 11.5 L12.5 4.5" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      )
    case 'not_connected':
      return (
        <svg {...common}>
          <path d="M4.5 4.5 L11.5 11.5 M11.5 4.5 L4.5 11.5" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" />
        </svg>
      )
    case 'unchecked':
      return (
        <svg {...common}>
          <path d="M5.8 6.2 Q5.8 3.6 8 3.6 Q10.2 3.6 10.2 5.8 Q10.2 7.4 8.4 8.2 Q8 8.4 8 9.4" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" />
          <circle cx="8" cy="12.2" r="1.2" fill="currentColor" />
        </svg>
      )
    case 'needs_setup':
      return (
        <svg {...common}>
          <path d="M8 3 L8 9.5" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" />
          <circle cx="8" cy="12.5" r="1.4" fill="currentColor" />
        </svg>
      )
    case 'checking':
      return (
        <svg {...common} className="spin">
          <path d="M8 2.5 A5.5 5.5 0 1 1 2.5 8" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
        </svg>
      )
  }
}
