// 도움말 자료의 모양. 내용은 topics.ts에 있고, 여기에는 타입과 화면 연결만 둔다.
// 글 안의 표시: [[단추나 칸 이름]]은 굵은 글씨로 보인다(화면 소스에 같은 이름이 있어야 한다).
// {{주제 번호|글}}은 다른 주제로 가는 링크다(주제 번호가 있어야 한다).

export type Block =
  | { kind: 'p'; text: string }
  | { kind: 'list'; items: string[] }
  | { kind: 'steps'; items: string[] }
  | { kind: 'terms'; only?: string[] } // 용어 목록(TERMS)을 그린다. only가 있으면 그 용어만 그린다

export type Topic = {
  id: string
  title: string
  blocks: Block[]
}

// 용어 하나. metrics는 이 용어가 설명하는 지표 이름이다(화면이 쓰는 지표는 모두 여기에 있어야 한다).
export type Term = {
  term: string
  meaning: string
  reading?: string // 화면에서 이렇게 읽습니다(뜻 다음에 쓴다)
  metrics?: string[]
}
