// 도움말 칸. 오른쪽에서 열리고, 뒤의 화면은 그대로 있다(막지 않는다). 열 때 지금 화면의 도움말을 보인다.
// 사용자가 다른 주제를 골라 읽는 중이면 화면이 바뀌어도 그 주제를 그대로 두고 "지금 화면의 도움말"을 보인다.

import { useEffect, useId, useRef, useState, type KeyboardEvent } from 'react'
import { SCREEN_NAME, SCREEN_TOPIC, type ScreenId } from '../help/screens'
import { TERMS, TOPICS } from '../help/topics'
import type { Block, Term, Topic } from '../help/model'
import { NO_RESULT, pieces, searchTopics, termsShown, type Piece } from '../help/text'

function topicById(id: string): Topic | undefined {
  return TOPICS.find((topic) => topic.id === id)
}

function Rich({ text, onLink }: { text: string; onLink: (topic: string) => void }) {
  return (
    <>
      {pieces(text).map((piece: Piece, index) => {
        if (piece.kind === 'ui') {
          return <strong key={index}>{piece.value}</strong>
        }
        if (piece.kind === 'link') {
          return (
            <button key={index} type="button" className="help-link" onClick={() => onLink(piece.topic)}>
              {piece.value}
            </button>
          )
        }
        return <span key={index}>{piece.value}</span>
      })}
    </>
  )
}

function Terms({ only }: { only?: string[] }) {
  const shown: Term[] = termsShown(only, TERMS)
  return (
    <dl className="help-terms">
      {shown.map((term) => (
        <div key={term.term} className="help-term" data-term={term.term}>
          <dt>{term.term}</dt>
          <dd>
            <p>{term.meaning}</p>
            {term.reading && (
              <p>
                <strong>화면에서 이렇게 읽습니다.</strong> {term.reading}
              </p>
            )}
          </dd>
        </div>
      ))}
    </dl>
  )
}

function BlockView({ block, onLink }: { block: Block; onLink: (topic: string) => void }) {
  switch (block.kind) {
    case 'p':
      return (
        <p>
          <Rich text={block.text} onLink={onLink} />
        </p>
      )
    case 'list':
      return (
        <ul>
          {block.items.map((item) => (
            <li key={item}>
              <Rich text={item} onLink={onLink} />
            </li>
          ))}
        </ul>
      )
    case 'steps':
      return (
        <ol>
          {block.items.map((item) => (
            <li key={item}>
              <Rich text={item} onLink={onLink} />
            </li>
          ))}
        </ol>
      )
    case 'terms':
      return <Terms only={block.only} />
  }
}

// 칸은 dialog다. 다른 대화 상자가 이미 열려 있으면 showModal()로 위에 열고(모달 밖은 누를 수 없으므로),
// 아니면 show()로 열어 뒤 화면을 그대로 쓸 수 있게 한다. topic이 있으면 그 주제부터 보인다.
export function HelpDrawer({ screen, startTopic, onClose }: { screen: ScreenId; startTopic?: string; onClose: () => void }) {
  const headingId = useId()
  const searchId = useId()
  const headingRef = useRef<HTMLHeadingElement>(null)
  const [picked, setPicked] = useState<string | null>(startTopic ?? null) // 사용자가 고른 주제. null이면 지금 화면의 주제를 보인다.
  const [query, setQuery] = useState('')
  const [jump, setJump] = useState<{ term: string | null } | null>(null) // 마지막으로 고른 곳. 찾기에서 용어를 고르면 그 용어로 간다.
  const boxRef = useRef<HTMLDialogElement>(null)

  // 열면 대화 상자로 열고, 초점을 칸 안으로 옮긴다.
  useEffect(() => {
    const dialog = boxRef.current
    const opener = document.activeElement
    if (dialog && !dialog.open) {
      const modalOpen = Array.from(document.querySelectorAll('dialog[open]')).some((item) => item !== dialog)
      if (modalOpen) {
        dialog.showModal()
      } else {
        dialog.show()
      }
    }
    headingRef.current?.focus()
    // 닫으면 열었던 단추로 초점을 돌려보낸다(옆 칸의 도움말 단추일 수도 있다)
    return () => {
      if (opener instanceof HTMLElement && opener.isConnected) {
        opener.focus()
      }
    }
  }, [])

  const screenTopic = SCREEN_TOPIC[screen]
  const currentId = picked ?? screenTopic
  const topic = topicById(currentId) ?? topicById(screenTopic)
  const hits = searchTopics(query, TOPICS, TERMS)
  const searching = query.trim() !== ''

  // 주제가 바뀌면 칸을 맨 위로 돌린다(아래 순서의 효과가 나중에 돌아 용어 위치로 간다).
  useEffect(() => {
    if (boxRef.current) {
      boxRef.current.scrollTop = 0
    }
  }, [currentId])

  // 찾기에서 고른 용어가 있으면 그 용어가 보이는 자리로 간다.
  useEffect(() => {
    const box = boxRef.current
    if (!box) {
      return
    }
    const target = jump?.term
    const node = target
      ? Array.from(box.querySelectorAll<HTMLElement>('[data-term]')).find((item) => item.dataset.term === target)
      : undefined
    if (node) {
      node.scrollIntoView({ block: 'start' })
    } else {
      box.scrollTop = 0
    }
  }, [jump])

  function choose(id: string, term?: string) {
    setPicked(id)
    setQuery('')
    setJump({ term: term ?? null })
  }

  function onKey(event: KeyboardEvent<HTMLElement>) {
    if (event.key === 'Escape') {
      event.preventDefault() // 닫는 일은 onClose가 맡는다
      event.stopPropagation()
      onClose()
    }
  }

  return (
    <dialog
      ref={boxRef}
      id="help-drawer"
      className="help-drawer"
      aria-labelledby={headingId}
      onKeyDown={onKey}
      onCancel={(event) => {
        event.preventDefault()
        onClose()
      }}
    >
      <div className="help-head">
        <h2 id={headingId} tabIndex={-1} ref={headingRef}>
          도움말
        </h2>
        <button type="button" onClick={onClose}>
          닫기
        </button>
      </div>
      <p className="help-now">
        지금 화면: <strong>{SCREEN_NAME[screen]}</strong>
        {picked !== null && picked !== screenTopic && (
          <>
            {' '}
            <button
              type="button"
              className="help-back"
              onClick={() => {
                setPicked(null)
                setJump(null)
              }}
            >
              지금 화면의 도움말
            </button>
          </>
        )}
      </p>
      <label htmlFor={searchId} className="help-search-label">
        도움말에서 찾기
      </label>
      <input
        id={searchId}
        type="search"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
        placeholder="예: 95백분위, ssh"
      />
      {searching ? (
        <div className="help-results" aria-live="polite">
          {hits.length === 0 && <p>{NO_RESULT}</p>}
          {hits.length > 0 && (
            <ul>
              {hits.map((hit) => (
                <li key={hit.topic.id}>
                  <button type="button" onClick={() => choose(hit.topic.id, hit.term)}>
                    {hit.topic.title}
                  </button>
                  <p className="help-snippet">{hit.snippet}</p>
                </li>
              ))}
            </ul>
          )}
        </div>
      ) : (
        <>
          <nav aria-label="도움말 주제">
            <ul className="help-topics">
              {TOPICS.map((item) => (
                <li key={item.id}>
                  <button
                    type="button"
                    aria-current={item.id === topic?.id ? 'true' : undefined}
                    onClick={() => choose(item.id)}
                  >
                    {item.title}
                  </button>
                </li>
              ))}
            </ul>
          </nav>
          {topic && (
            <article className="help-article">
              <h3>{topic.title}</h3>
              {topic.blocks.map((block, index) => (
                <BlockView key={index} block={block} onLink={choose} />
              ))}
            </article>
          )}
        </>
      )}
    </dialog>
  )
}
