// 잠깐 뜨는 결과의 목록과 알림. 화면 표시는 ui.tsx의 Toasts가 한다.
// toast(text, tone)을 부르면 4초 뒤 사라진다. bad는 alert로 읽히고, 나머지는 status로 읽힌다.

export type ToastItem = { id: number; text: string; tone: 'ok' | 'bad' }

let items: ToastItem[] = []
let seq = 0
const listeners = new Set<() => void>()

function emit(): void {
  listeners.forEach((listener) => listener())
}

export function toast(text: string, tone: 'ok' | 'bad' = 'ok'): void {
  seq += 1
  const id = seq
  items = [...items, { id, text, tone }]
  emit()
  window.setTimeout(() => {
    items = items.filter((item) => item.id !== id)
    emit()
  }, 4000)
}

export function subscribeToasts(listener: () => void): () => void {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

export function currentToasts(): ToastItem[] {
  return items
}
