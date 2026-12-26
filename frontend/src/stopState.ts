// 측정 종료 화면 상태. 서버가 준 값(종료 중인지, 마지막 실패 문구)과 지금 누른 요청 여부로 정한다.
// 실패 문구가 있으면 "가져오는 중"이 아니라 실패 화면(다시 종료, 포기하고 끝내기)을 보인다.
export type StopView = 'idle' | 'fetching' | 'failed'

export function stopView(state: { stopping: boolean; lastError: string | null; stopBusy: boolean }): StopView {
  if (state.lastError !== null) {
    return state.stopBusy ? 'fetching' : 'failed'
  }
  return state.stopping || state.stopBusy ? 'fetching' : 'idle'
}
