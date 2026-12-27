import type { ReactNode } from 'react'
import { routeHref } from '../route'

// 오류 문장은 글자로만 보인다. 여러 줄은 줄바꿈을 그대로 보여 준다.
export function ErrorText({ message }: { message: string | null }) {
  if (!message) {
    return null
  }
  return (
    <p role="alert" className="error">
      {message}
    </p>
  )
}

// 목록이나 화면의 실패: 문장과 다시 시도하는 단추
export function ErrorRetry({ message, onRetry }: { message: string | null; onRetry: () => void }) {
  if (!message) {
    return null
  }
  return (
    <div className="section-gap">
      <ErrorText message={message} />
      <button type="button" onClick={onRetry}>
        다시 시도
      </button>
    </div>
  )
}

export function HomeLink() {
  return <a href={routeHref({ name: 'home' })}>처음으로</a>
}

// 위치 표시: 프로젝트 목록 / 프로젝트 이름 / 측정 이름. 마지막 항목은 지금 화면이다.
export type Crumb = { label: string; href?: string }

export function Crumbs({ items }: { items: Crumb[] }) {
  return (
    <nav aria-label="위치" className="crumbs">
      <ol>
        {items.map((item, index) => {
          const last = index === items.length - 1
          return (
            <li key={`${index}:${item.label}`} aria-current={last ? 'page' : undefined}>
              {item.href && !last ? <a href={item.href}>{item.label}</a> : item.label}
            </li>
          )
        })}
      </ol>
    </nav>
  )
}

export function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="section">
      <h2>{title}</h2>
      {children}
    </section>
  )
}
