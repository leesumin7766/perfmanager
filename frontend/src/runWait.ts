// 앞 측정을 마무리하는 동안 기다리는 규칙(사이클 42). 시계와 잠을 바꿔 끼울 수 있게 해 시험한다.
export type WaitOutcome = 'free' | 'cancelled' | 'timeout'

export async function waitUntilFree(
  isBusy: () => Promise<boolean>,
  options: { limitMs: number; intervalMs: number; cancelled: () => boolean; sleep: (ms: number) => Promise<void>; now: () => number },
): Promise<WaitOutcome> {
  const end = options.now() + options.limitMs
  for (;;) {
    if (options.cancelled()) {
      return 'cancelled'
    }
    // 확인이 실패하면 아직 바쁜 것으로 보고 계속 기다린다(한도까지)
    const busy = await isBusy().catch(() => true)
    if (!busy) {
      return 'free'
    }
    if (options.now() >= end) {
      return 'timeout'
    }
    await options.sleep(options.intervalMs)
  }
}
