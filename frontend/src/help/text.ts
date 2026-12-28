// 도움말 글의 표시 풀이와 찾기. 화면과 테스트가 같이 쓴다.

import type { Term, Topic } from './model'

export type Piece = { kind: 'text'; value: string } | { kind: 'ui'; value: string } | { kind: 'link'; topic: string; value: string }

const TOKEN = /(\[\[[^\]]+\]\]|\{\{[^|}]+\|[^}]+\}\})/

// 글을 조각으로 나눈다. [[이름]]은 화면 이름, {{주제|글}}은 주제로 가는 링크다.
export function pieces(text: string): Piece[] {
  return text
    .split(TOKEN)
    .filter((part) => part !== '')
    .map((part): Piece => {
      if (part.startsWith('[[') && part.endsWith(']]')) {
        return { kind: 'ui', value: part.slice(2, -2) }
      }
      if (part.startsWith('{{') && part.endsWith('}}')) {
        const [topic, ...label] = part.slice(2, -2).split('|')
        return { kind: 'link', topic, value: label.join('|') }
      }
      return { kind: 'text', value: part }
    })
}

// 글 안의 화면 이름들(검사용)
export function uiNames(text: string): string[] {
  return pieces(text).flatMap((piece) => (piece.kind === 'ui' ? [piece.value] : []))
}

// 글 안의 주제 링크 대상(검사용)
export function linkTargets(text: string): string[] {
  return pieces(text).flatMap((piece) => (piece.kind === 'link' ? [piece.topic] : []))
}

// 주제의 글 전부(검사와 찾기에 쓴다). 용어 블록은 용어 목록을 포함한다.
export function topicTexts(topic: Topic): string[] {
  const texts = [topic.title]
  for (const block of topic.blocks) {
    if (block.kind === 'p') {
      texts.push(block.text)
    } else if (block.kind === 'list' || block.kind === 'steps') {
      texts.push(...block.items)
    }
  }
  return texts
}

export function termTexts(term: Term): string[] {
  return [term.term, term.meaning, term.reading ?? ''].filter((text) => text !== '')
}

// 찾기: 띄어쓰기와 대소문자를 가리지 않는다. 글 안의 표시([[ ]], {{ }})는 빼고 비교한다.
export function normalize(text: string): string {
  return text
    .replace(/\[\[|\]\]/g, '')
    .replace(/\{\{[^|}]+\|/g, '')
    .replace(/\}\}/g, '')
    .toLowerCase()
    .replace(/\s+/g, '')
}

// 용어 블록에 실제로 보이는 용어. only가 없으면 전부다. 화면과 찾기가 이 목록을 함께 쓴다.
export function termsShown(only: string[] | undefined, terms: Term[]): Term[] {
  return only === undefined ? terms : terms.filter((term) => only.includes(term.term))
}

export type SearchHit = { topic: Topic; snippet: string; term?: string } // term: 찾은 곳이 용어이면 그 용어 이름

// 제목, 본문, 그 주제에 보이는 용어에서 찾는다. 빈 찾기어는 결과가 없다(목록을 그대로 보인다).
export function searchTopics(query: string, topics: Topic[], terms: Term[]): SearchHit[] {
  const needle = normalize(query)
  if (needle === '') {
    return []
  }
  const hits: SearchHit[] = []
  for (const topic of topics) {
    const candidates: { text: string; term?: string }[] = topicTexts(topic).map((text) => ({ text }))
    for (const block of topic.blocks) {
      if (block.kind === 'terms') {
        const shown = termsShown(block.only, terms)
        // 용어 이름을 설명보다 먼저 본다. 이름으로 찾은 용어가 설명 글의 다른 용어보다 앞에 온다.
        for (const term of shown) {
          candidates.push({ text: term.term, term: term.term })
        }
        for (const term of shown) {
          for (const text of termTexts(term).slice(1)) {
            candidates.push({ text, term: term.term })
          }
        }
      }
    }
    const found = candidates.find((candidate) => normalize(candidate.text).includes(needle))
    if (found !== undefined) {
      hits.push({ topic, snippet: snippetOf(found.text, needle), term: found.term })
    }
  }
  return hits
}

// 찾은 곳 주변의 짧은 글
export function snippetOf(text: string, needle: string): string {
  const plain = text.replace(/\[\[|\]\]/g, '').replace(/\{\{[^|}]+\|/g, '').replace(/\}\}/g, '')
  const index = normalize(plain).indexOf(needle)
  if (index < 0 || plain.length <= 60) {
    return plain.length <= 60 ? plain : `${plain.slice(0, 57)}...`
  }
  const start = Math.max(0, Math.floor(index * (plain.length / normalize(plain).length)) - 20)
  const slice = plain.slice(start, start + 60)
  return `${start > 0 ? '...' : ''}${slice}${start + 60 < plain.length ? '...' : ''}`
}

export const NO_RESULT = '찾는 내용이 없습니다.'
