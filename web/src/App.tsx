import { useEffect, useState, type FormEvent } from 'react'

type Row = Record<string, string | number>

type Option = { id: string; name: string; club?: string }
type Group = { slot: string; options: Option[] }

type Answer = {
  message?: string
  headline?: string
  proof?: Row[]
  summary?: string | null
  answer_type?: string
  read_as?: string
  sql?: string
  assumptions?: string[]
  coverage_note?: string
  cutoff_note?: string
  season?: string
  source?: string
  data_as_of?: string | null
  candidates?: Group[]
  rephrasings?: string[]
  request?: Record<string, unknown>
  picks?: Record<string, string>
  question_id?: number
}

type Example = { question: string; answer: Answer }

function columns(proof: Row[] = []) {
  return Object.keys(proof[0] ?? {}).filter((key) => key !== 'url')
}

function top(proof: Row[] = []) {
  return proof.filter((row, i) => (typeof row.rank === 'number' ? row.rank <= 10 : i < 10))
}

function linked(row: Row) {
  return row.url && Object.keys(row).find((key) => typeof row[key] === 'string')
}

export default function App() {
  const [question, setQuestion] = useState('')
  const [answer, setAnswer] = useState<Answer | null>(null)
  const [loading, setLoading] = useState(false)
  const [examples, setExamples] = useState<Example[]>([])
  const [showAll, setShowAll] = useState(false)
  const [changing, setChanging] = useState(false)
  const [previous, setPrevious] = useState<object>()
  const [followUpOf, setFollowUpOf] = useState<number>()
  const [flagged, setFlagged] = useState<number>()

  useEffect(() => {
    fetch('/api/examples')
      .then((response) => (response.ok ? response.json() : []))
      .then(setExamples)
      .catch(() => {})
  }, [])

  function ask(event: FormEvent) {
    event.preventDefault()
    send({ question, ...previous, follow_up_of: previous && followUpOf })
  }

  function flag(id: number) {
    fetch('/api/feedback', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question_id: id }),
    }).then((res) => { if (res.ok) setFlagged(id) }).catch(() => {})
  }

  function choose(slot: string, id: string) {
    send({ question, request: answer?.request, picks: { ...answer?.picks, [slot]: id } })
  }

  async function send(body: { question: string; [key: string]: unknown }) {
    setLoading(true)
    setChanging(false)
    setShowAll(false)
    try {
      const response = await fetch('/api/ask', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      })
      const next: Answer = response.ok ? await response.json() : { message: 'Something went wrong. Please try again.' }
      if (next.request) {
        setPrevious({ previous: next.request, previous_question: body.question, previous_sql: next.sql })
        setFollowUpOf(next.question_id)
      }
      setAnswer(next)
    } catch {
      setAnswer({ message: 'Could not reach the server. Please try again.' })
    }
    setLoading(false)
  }

  function candidateLists(groups: Group[]) {
    return groups.map((group) => (
      <ul className="examples" key={group.slot}>
        {group.options.map((option) => (
          <li key={option.id}>
            <button type="button" disabled={loading} onClick={() => choose(group.slot, option.id)}>
              {option.club ? `${option.name} (${option.club})` : option.name}
            </button>
          </li>
        ))}
      </ul>
    ))
  }

  const proof = answer?.proof ?? []
  const short = answer?.cutoff_note && proof.length > 10 && !showAll ? top(proof) : proof
  const rows = short.length ? short : proof

  return (
    <main>
      <h1>Soccer Stats AI</h1>
      <form onSubmit={ask}>
        <label htmlFor="question">Ask a football stats question</label>
        <div className="ask">
          <input
            id="question"
            value={question}
            maxLength={300}
            placeholder="Haaland's goals in his last 5 games"
            onChange={(event) => {
              setQuestion(event.target.value)
              setAnswer((current) => current && { ...current, candidates: undefined })
            }}
          />
          <button disabled={loading || !question.trim()}>{loading ? 'Working…' : 'Ask'}</button>
        </div>
        <p className="source">Questions are saved for 90 days to improve answers.</p>
      </form>

      {examples.length > 0 && (
        <section aria-label="Example questions">
          <p>Example questions</p>
          <ul className="examples">
            {examples.map((example) => (
              <li key={example.question}>
                <button type="button" disabled={loading} onClick={() => {
                  setPrevious({ previous: example.answer.request, previous_question: example.question, previous_sql: example.answer.sql })
                  setFollowUpOf(undefined)
                  setAnswer(example.answer)
                }}>{example.question}</button>
              </li>
            ))}
          </ul>
        </section>
      )}

      <p className="visually-hidden" aria-live="polite">{answer?.message ?? answer?.headline ?? ''}</p>
      {answer?.message && <p className="message">{answer.message}</p>}
      {answer?.message && answer.candidates && candidateLists(answer.candidates)}
      {answer?.rephrasings && (
        <ul className="examples">
          {answer.rephrasings.map((rephrasing) => (
            <li key={rephrasing}>
              <button type="button" disabled={loading} onClick={() => {
                setQuestion(rephrasing)
                setPrevious(undefined)
                send({ question: rephrasing })
              }}>{rephrasing}</button>
            </li>
          ))}
        </ul>
      )}
      {answer?.headline && (
        <article>
          <h2>{answer.headline}</h2>
          {answer.coverage_note && <p className="source">{answer.coverage_note}</p>}
          {answer.read_as && <p className="source">{answer.answer_type === 'verified' && <strong>Verified. </strong>}{answer.answer_type === 'computed' && <strong>Computed. </strong>}Read as: {answer.read_as}</p>}
          {answer.assumptions && answer.assumptions.length > 0 && (
            <ul className="examples" aria-label="Assumptions">
              {answer.assumptions.map((label) => <li key={label} className="source">{label}</li>)}
            </ul>
          )}
          {answer.sql && <details><summary>Query</summary><pre className="table-scroll"><code>{answer.sql}</code></pre></details>}
          <div className="table-scroll" role="region" aria-label="Proof table" tabIndex={0}>
            <table>
              <thead>
                <tr>
                  {columns(answer.proof).map((key) => (
                    <th key={key}>{key[0].toUpperCase() + key.slice(1)}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((row, i) => (
                  <tr key={i}>
                    {columns(answer.proof).map((key) => (
                      <td key={key}>
                        {key === linked(row) ? (
                          <a href={String(row.url)} target="_blank" rel="noreferrer">{row[key]}</a>
                        ) : (
                          row[key]
                        )}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {rows.length < proof.length && <button type="button" className="link" onClick={() => setShowAll(true)}>Show all {proof.length}</button>}
          {answer.cutoff_note && <p className="source">{answer.cutoff_note}</p>}
          {answer.summary && <p>{answer.summary}</p>}
          {answer.candidates && (
            <>
              <button type="button" className="link" disabled={loading} onClick={() => setChanging(!changing)}>Not who you meant?</button>
              {changing && candidateLists(answer.candidates)}
            </>
          )}
          {answer.question_id && (flagged === answer.question_id ? (
            <p className="source">Thanks, this answer is flagged for review.</p>
          ) : (
            <button type="button" className="link" onClick={() => flag(answer.question_id!)}>👎 Wrong answer?</button>
          ))}
          <p className="source">{answer.season && `Season ${answer.season}. `}Source: {answer.source}. {answer.data_as_of && `Data as of ${new Date(answer.data_as_of).toLocaleString()}. `}{answer.proof?.[0]?.url && 'Links open the page on ESPN.'}</p>
        </article>
      )}
    </main>
  )
}
