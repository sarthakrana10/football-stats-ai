import '@fontsource-variable/sofia-sans/wght.css'
import '@fontsource-variable/sofia-sans-extra-condensed/wght.css'
import './app.css'
import { useEffect, useRef, useState, type CSSProperties } from 'react'
import AnswerView, { type Answer, type Option } from './AnswerView.tsx'
import AskBox, { type Chosen } from './AskBox.tsx'
import { clubColour, type Name } from './clubs.ts'
import { Cross, House, Pitch } from './drawings.tsx'
import Loading from './Loading.tsx'

/** What a follow-up is read together with: up to three questions, each with what the page showed for it, and the ids of the names in them. */
type Context = { earlier: { question: string; headline: string }[]; follow_up_of?: number; known: Chosen }
/** The context is what this tab's own follow-ups are asked in. "from" is what its question was asked in. */
type Tab = { id: number; question: string; chosen: Chosen; from?: Context; context?: Context; answer?: Answer; request?: AbortController }
type Example = { question: string; answer: Answer }

const HOME = 0
const canHover = matchMedia('(hover: hover)').matches

const spaced = (text: string) => ` ${text.replace(/[^\p{L}\p{N}]+/gu, ' ')} `

function clubFor(answer: Answer | undefined, names: Name[]) {
  if (!answer || answer.message) return null
  const ahead = answer.card?.versus?.reduce((a, b) => (b.value > a.value ? b : a)).name
  const first = answer.proof?.[0]
  const who = ahead ?? first?.player
  const named = answer.headline?.match(/\(([^()]+)\):/)?.[1]
  const team = first?.team ?? answer.request?.team
  const headline = spaced(answer.headline ?? '')
  const at = (entry: Name) => headline.indexOf(spaced(entry[1]))
  const find = (name: unknown) => names.find((entry) => entry[1] === name)
  const known = find(who) ?? (!named && !team ? names.find((entry) => entry[2] && at(entry) >= 0) : undefined)
  const teamNamed = names.filter((entry) => !entry[2] && at(entry) >= 0).sort((a, b) => at(a) - at(b))[0]
  return (known && (known[2] ?? known[1])) ?? named ?? find(team)?.[1] ?? teamNamed?.[1] ?? null
}

export default function App() {
  const [tabs, setTabs] = useState<Tab[]>([])
  const [openId, setOpenId] = useState(HOME)
  const [examples, setExamples] = useState<Example[]>([])
  const [names, setNames] = useState<Name[]>([])
  const nextId = useRef(1)
  const page = useRef<HTMLDivElement>(null)

  const tab = tabs.find((entry) => entry.id === openId)
  const answer = tab?.answer
  const { colour, darkText } = clubColour(clubFor(answer, names))

  useEffect(() => {
    const load = (path: string) => fetch(path).then((response) => (response.ok ? response.json() : []))
    load('/api/examples').then(setExamples).catch(() => {})
    load('/api/names').then(setNames).catch(() => {})
  }, [])

  useEffect(() => {
    scrollTo(0, 0)
    page.current?.querySelector('[aria-current=true]')?.scrollIntoView({ block: 'nearest', inline: 'start' })
    if (canHover && !answer?.candidates) page.current?.querySelector<HTMLInputElement>('.ask input')?.focus({ preventScroll: true })
  }, [openId, answer])

  const change = (id: number, changes: Partial<Tab>) => setTabs((all) => all.map((entry) => (entry.id === id ? { ...entry, ...changes } : entry)))

  async function send(id: number, question: string, chosen: Chosen, from: Context | undefined, extra: object, request: AbortController) {
    let next: Answer
    try {
      const response = await fetch('/api/ask', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ question, chosen, ...extra }),
        signal: request.signal,
      })
      next = response.ok ? await response.json() : { message: 'Something went wrong. Please try again.' }
    } catch {
      if (request.signal.aborted) return
      next = { message: 'Could not reach the server. Please try again.' }
    }
    change(id, { answer: next, context: contextOf(question, next, chosen, from) })
  }

  function contextOf(question: string, next: Answer, chosen: Chosen, from?: Context): Context | undefined {
    if (!next.request) return from
    const turn = { question: next.rewritten ?? question, headline: next.card?.say ?? next.headline ?? next.message ?? '' }
    return { earlier: [...(from?.earlier ?? []), turn].slice(-3), follow_up_of: next.question_id, known: { ...from?.known, ...chosen, ...next.names } }
  }

  function ask(typed: string, chosen: Chosen = {}, from?: Context) {
    const id = nextId.current++
    // The server says where a name is by counting letters, so an accented letter must be one letter here too.
    const question = typed.normalize('NFC')
    const request = new AbortController()
    setTabs((all) => [...all, { id, question, chosen, from, context: from, request }])
    setOpenId(id)
    send(id, question, chosen, from, from ?? {}, request)
  }

  /** Asks a question the app wrote. Its names were never typed, so their ids go with it. */
  function askOurs(question: string, from?: Context) {
    const ours = Object.entries({ ...tab?.context?.known, ...answer?.names }).filter(([name, id]) => id && question.includes(name))
    ask(question, Object.fromEntries(ours), from)
  }

  /** Puts the full names that were picked in the question and sends it again in the same tab. */
  function pick(picks: (Option | null)[]) {
    if (!tab || !answer?.candidates) return
    const groups = answer.candidates
    const letters = [...(answer.rewritten ?? tab.question)]
    const places = groups.flatMap(({ at }, i) => at.map(([start, end]) => ({ start, end, name: picks[i]?.name })))
    for (const { start, end, name } of places.sort((a, b) => b.start - a.start)) if (name) letters.splice(start, end - start, name)
    const text = letters.join('')
    const chosen = { ...tab.chosen, ...Object.fromEntries(groups.map(({ written }, i) => [picks[i]?.name ?? written, picks[i]?.id ?? null])) }
    const question = answer.rewritten ? tab.question : text
    const request = new AbortController()
    change(tab.id, { question, answer: undefined, chosen, request })
    send(tab.id, question, chosen, tab.from, { ...tab.from, ...(answer.rewritten && { rewritten: text }) }, request)
  }

  function openExample(example: Example) {
    const id = nextId.current++
    setTabs((all) => [...all, { id, question: example.question, chosen: {}, answer: example.answer, context: contextOf(example.question, example.answer, {}) }])
    setOpenId(id)
  }

  function close(id: number) {
    const at = tabs.findIndex((entry) => entry.id === id)
    tabs[at].request?.abort()
    const rest = tabs.filter((entry) => entry.id !== id)
    setTabs(rest)
    if (id === openId) setOpenId((rest[at] ?? rest.at(-1))?.id ?? HOME)
  }

  const chips = answer?.card?.chips ?? []

  return (
    <div className="site" ref={page} data-ink={darkText ? 'dark' : undefined} style={{ '--club': colour } as CSSProperties}>
      <Pitch />
      <header>
        <button type="button" className="home" aria-label="Soccer Stats, home" title="Go to the home page" aria-current={tab ? undefined : 'page'} onClick={() => setOpenId(HOME)}>
          <House />Soccer Stats
        </button>
        <nav aria-label="Your questions">
          {tabs.map((entry) => {
            const label = entry.answer?.card?.tab ?? entry.question
            return (
              <span className="tab" key={entry.id} aria-current={entry.id === openId}>
                <button type="button" title={entry.question} onClick={() => setOpenId(entry.id)}><span>{label}</span></button>
                <button type="button" className="close" title="Close" aria-label={`Close ${label}`} onClick={() => close(entry.id)}><Cross /></button>
              </span>
            )
          })}
        </nav>
      </header>
      <p className="visually-hidden" aria-live="polite">{answer && (answer.message ?? answer.card?.say ?? answer.headline)}</p>
      {tab ? (
        <>
          <main key={tab.id}>
            <p className="question">{tab.question}</p>
            {answer?.rewritten && <p className="full-question">Answering: {answer.rewritten}</p>}
            {answer ? <AnswerView answer={answer} onPick={pick} onAsk={(rephrased) => askOurs(rephrased)} /> : <Loading />}
          </main>
          <div className="dock">
            {chips.length > 0 && <div className="chips">{chips.map((chip) => <button type="button" key={chip} onClick={() => askOurs(chip, tab.context)}>{chip}</button>)}</div>}
            <AskBox key={tab.id} names={names} opensUp working={!answer} onAsk={(question, picked) => ask(question, picked, tab.context)} placeholder={!answer || tab.context ? 'Ask a follow-up' : 'Ask another question'} />
          </div>
        </>
      ) : (
        <main className="start">
          <h1>Ask for any football stat</h1>
          <AskBox key="home" names={names} onAsk={ask} placeholder="Ask about a player or team" />
          <div className="chips">
            {examples.map((example) => <button type="button" key={example.question} onClick={() => openExample(example)}>{example.question}</button>)}
          </div>
          <p className="foot">Questions are saved for 90 days to improve answers.</p>
        </main>
      )}
    </div>
  )
}
