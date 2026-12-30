// 측정 장비의 실패 문장을 이유와 원문으로 나눈다(사이클 32). 서버는 "이유 + 빈 줄 + 도구 출력"으로 보낸다.
// 빈 줄이 없으면 전부 이유다(예전 문장과 다른 실패는 그대로 보인다). 원문은 이미 가려져 있다.
export function splitFailure(text: string): { reason: string; raw: string | null } {
  const at = text.indexOf('\n\n')
  if (at < 0) {
    return { reason: text, raw: null }
  }
  const raw = text.slice(at + 2)
  return { reason: text.slice(0, at), raw: raw === '' ? null : raw }
}
