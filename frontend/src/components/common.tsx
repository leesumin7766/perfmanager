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

export function HomeLink() {
  return <a href={routeHref({ name: 'home' })}>처음으로</a>
}

export function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="section">
      <h2>{title}</h2>
      {children}
    </section>
  )
}
