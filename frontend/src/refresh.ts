// 다시 읽기(10초마다, 창에 초점이 돌아올 때)에서 쓰는 판단. 화면 코드와 분리해 시험한다.

export const CONNECTION_FIELDS = ['host', 'port', 'username', 'key_path'] as const

type Connected = { id: number } & Partial<Record<(typeof CONNECTION_FIELDS)[number], unknown>>

// 접속 정보가 바뀐 장비의 번호. 새로 생긴 장비나 사라진 장비는 연결 상태를 건드리지 않는다.
export function changedConnectionIds(before: Connected[], after: Connected[]): number[] {
  const old = new Map(before.map((device) => [device.id, device]))
  return after
    .filter((device) => {
      const previous = old.get(device.id)
      return (
        previous !== undefined &&
        CONNECTION_FIELDS.some((key) => JSON.stringify(previous[key]) !== JSON.stringify(device[key]))
      )
    })
    .map((device) => device.id)
}

// 조용한 다시 읽기의 판단. 응답은 지금 화면의 값과 비교한다(마지막 읽기와 비교하면 다른 창의 변경을 놓친다).
// 읽는 동안 사용자가 바꾼 것이 있으면(version이 달라졌으면) 그 응답은 버린다.
export function shouldApplyQuiet<T>(current: T, next: T, startVersion: number, nowVersion: number): boolean {
  if (startVersion !== nowVersion) {
    return false
  }
  return JSON.stringify(current) !== JSON.stringify(next)
}
