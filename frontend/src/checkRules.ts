// 24단계 화면 규칙. 칸을 보일지, 비밀번호를 남길지, 안내를 지울지, 장비 이유를 어떻게 보일지를 정한다.
// 화면 컴포넌트는 이 함수들의 결과대로 보이기만 한다(순수 함수라서 테스트한다).

// 지문 단계의 비밀번호 칸.
// 장비 탭(showRun): 지문이 나온 뒤에도 칸을 계속 보인다. 입력 중에 칸이 사라지지 않게 하려고 값으로 정하지 않는다.
// 맵(showRun 거짓): 위 접속 정보 양식에 칸이 이미 있으므로 지문 단계에 칸을 또 만들지 않는다. 비어 있으면 위 칸을 쓰라고 알린다.
export type FingerprintPasswordField = 'input' | 'hint' | 'none'

export function fingerprintPasswordField(askPassword: boolean, showRun: boolean, password: string): FingerprintPasswordField {
  if (!askPassword) {
    return 'none'
  }
  if (showRun) {
    return 'input'
  }
  return password === '' ? 'hint' : 'none'
}

// 연결 확인이 실패했을 때 비밀번호를 남기는지. 저장된 키와 다른 서버(changed_host_key)만 지운다.
// 나머지(지문 확인, 연결 안 됨, 틀린 비밀번호, 시간 초과, 포트 잘못 적음)는 남겨 다시 치지 않게 한다.
// code가 null이면 서버 키 문제가 아닌 실패다.
export function keepPasswordAfterFailure(code: string | null): boolean {
  return code !== 'changed_host_key'
}

// 시작 안내가 아직 맞는 안내인지. 장비, 시나리오 경로, 주소만 넣기 값과 방식, 비밀번호 칸 값이 하나라도 바뀌면 안내를 지운다.
// 비밀번호는 객체의 같음(identity)으로 본다. 칸을 고칠 때마다 새 객체가 되므로, 되돌려도 다시 살아나지 않는다.
export type NoticeContext = {
  job: string
  chosen: string
  script: string
  simple: string
  passwords: object
}

export function sameNoticeContext(saved: NoticeContext, now: NoticeContext): boolean {
  return saved.job === now.job && saved.chosen === now.chosen && saved.script === now.script
    && saved.simple === now.simple && saved.passwords === now.passwords
}

// 연결하지 못한 장비의 이유 문장. 지문이 있는 장비는 바로 아래 수락 단추를 가리키는 문장으로 보인다.
// 서버가 주는 문장(맵에서 확인하라는 말)은 다른 화면에서도 쓰므로 여기서만 바꾼다.
export function deviceReasonText(device: { reason: string; fingerprint: string | null }): string {
  if (device.fingerprint !== null) {
    return '처음 접속하는 서버입니다. 아래에서 지문을 확인하세요.'
  }
  return device.reason
}
