// 연결 확인이 실패한 이유를 관계있는 칸에 잇는다(30단계 사이클 24). 문장은 서버의 것 그대로다.
// 판단만 여기서 한다. 어느 칸도 아니면 null이고, 그때는 양식 위쪽에 보인다.
export type ConnectionField = 'host' | 'port' | 'password' | 'key'

// keyAuth는 이 장비가 SSH 키로 인증하는지다(인증 실패는 키 또는 비밀번호 칸에 잇는다).
export function fieldOfConnectionError(message: string, keyAuth: boolean): ConnectionField | null {
  if (message.includes('서버가 연결을 거절했습니다')) {
    return 'port' // 주소는 닿지만 그 포트에서 듣는 곳이 없다
  }
  if (message.includes('서버에 연결하지 못했습니다') || message.includes('서버 응답이 제한 시간을 넘었습니다')) {
    return 'host' // 주소를 찾을 수 없음·닿지 않음(서버가 거절과 구분하지 않으므로 거절도 여기에 든다)
  }
  if (message.includes('인증에 실패했습니다') || message.includes('비밀번호 또는 SSH 키 파일이 필요합니다')) {
    return keyAuth ? 'key' : 'password'
  }
  if (message.includes('키 파일을 읽지 못했습니다')) {
    return 'key'
  }
  return null
}
