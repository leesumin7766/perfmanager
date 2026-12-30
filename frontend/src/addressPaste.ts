// 주소 칸에 붙여 넣은 접속 명령을 사용자, 주소, 포트, 키 경로로 나눈다(30단계 사이클 19).
// 나눌 수 없으면 null이다(그때는 붙여 넣은 글자를 그대로 둔다). 비밀번호가 든 모양은 나누지 않고 막는다.

export type SplitAddress = { user?: string; host: string; port?: number; keyPath?: string }
export type PasteResult = { ok: true; value: SplitAddress } | { ok: false; message: string } | null

const PASSWORD_MESSAGE = '주소에 비밀번호를 넣지 마세요.'

// 공백으로 나누되 큰따옴표 안의 공백은 그대로 둔다. 따옴표 자체는 뗀다.
function tokens(text: string): string[] {
  const parts: string[] = []
  let current = ''
  let quoted = false
  let started = false
  for (const ch of text) {
    if (ch === '"') {
      quoted = !quoted
      started = true
    } else if (/\s/.test(ch) && !quoted) {
      if (started) {
        parts.push(current)
        current = ''
        started = false
      }
    } else {
      current += ch
      started = true
    }
  }
  if (quoted) {
    return [] // 닫히지 않은 따옴표는 나누지 않는다
  }
  if (started) {
    parts.push(current)
  }
  return parts
}

function portOf(text: string): number | null {
  if (!/^\d+$/.test(text)) {
    return null
  }
  const value = Number(text)
  return value >= 1 && value <= 65535 ? value : null
}

// "host", "host:22", "[::1]:22", "::1"(포트 없는 IPv6)을 주소와 포트로 나눈다.
function hostAndPort(text: string): { host: string; port?: number } | null {
  if (text.startsWith('[')) {
    const close = text.indexOf(']')
    if (close < 0) {
      return null
    }
    const host = text.slice(1, close)
    const rest = text.slice(close + 1)
    if (rest === '') {
      return host === '' ? null : { host }
    }
    if (!rest.startsWith(':')) {
      return null
    }
    const port = portOf(rest.slice(1))
    return port === null || host === '' ? null : { host, port }
  }
  const colons = text.split(':').length - 1
  if (colons === 0) {
    return text === '' ? null : { host: text }
  }
  if (colons === 1) {
    const [host, portText] = text.split(':')
    const port = portOf(portText)
    return host === '' || port === null ? null : { host, port }
  }
  return { host: text } // 두 개 이상이면 포트 없는 IPv6 주소다
}

// 붙여 넣은 글자를 나눈다. 나눌 수 없으면 null, 비밀번호가 있으면 ok가 false다.
export function splitAddress(text: string): PasteResult {
  const trimmed = text.trim()
  if (trimmed === '') {
    return null
  }
  let keyPath: string | undefined
  let port: number | undefined
  let target: string | undefined
  let parts: string[]
  if (/^ssh\s/.test(trimmed)) {
    parts = tokens(trimmed).slice(1)
    if (parts.length === 0) {
      return null
    }
    for (let index = 0; index < parts.length - 1; index += 1) {
      const flag = parts[index]
      if (flag === '-p') {
        const value = portOf(parts[index + 1] ?? '')
        if (value === null) {
          return null
        }
        port = value
        index += 1
      } else if (flag === '-i') {
        keyPath = parts[index + 1]
        if (!keyPath) {
          return null
        }
        index += 1
      } else {
        return null // 알 수 없는 옵션은 나누지 않는다
      }
    }
    target = parts[parts.length - 1]
  } else {
    if (/\s/.test(trimmed)) {
      return null
    }
    target = trimmed
  }
  if (!target) {
    return null
  }
  let user: string | undefined
  let address = target
  const at = target.lastIndexOf('@')
  if (at >= 0) {
    const who = target.slice(0, at)
    address = target.slice(at + 1)
    if (who.includes(':')) {
      return { ok: false, message: PASSWORD_MESSAGE }
    }
    if (who === '') {
      return null
    }
    user = who
  }
  const parsed = hostAndPort(address)
  if (parsed === null) {
    return null
  }
  if (parsed.port !== undefined) {
    port = parsed.port
  }
  const value: SplitAddress = { host: parsed.host }
  if (user !== undefined) {
    value.user = user
  }
  if (port !== undefined) {
    value.port = port
  }
  if (keyPath !== undefined) {
    value.keyPath = keyPath
  }
  return { ok: true, value }
}
