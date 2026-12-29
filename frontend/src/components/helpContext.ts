// 도움말 칸을 여는 함수를 나눠 준다. Shell이 값을 넣고, 대화 상자의 도움말 단추와 Sheet가 쓴다.
import { createContext, useContext } from 'react'

export const HelpContext = createContext<(topic?: string) => void>(() => undefined)

export function useHelp(): { open: (topic?: string) => void } {
  return { open: useContext(HelpContext) }
}
