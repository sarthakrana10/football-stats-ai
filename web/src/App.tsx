import { useEffect, useState, type FormEvent } from 'react'

type Row = Record<string, string | number>

type Answer = {
  message?: string
  headline?: string
  proof?: Row[]
  summary?: string | null
  season?: string
  source?: string
  data_as_of?: string | null
}

type Example = { question: string; answer: Answer }

function columns(proof: Row[] = []) {
  return Object.keys(proof[0] ?? {}).filter((key) => key !== 'url')
}

function linked(row: Row) {
  return Object.keys(row).find((key) => typeof row[key] === 'string')
}

export default function App() {
  const [question, setQuestion] = useState('')
  const [answer, setAnswer] = useState<Answer | null>(null)
  const [loading, setLoading] = useState(false)
  const [examples, setExamples] = useState<Example[]>([])

  useEffect(() => {
    fetch('/api/examples')
      .then((response) => (response.ok ? response.json() : []))
      .then(setExamples)
      .catch(() => {})
  }, [])

  async function ask(event: FormEvent) {
    event.preventDefault()
    setLoading(true)
    try {
      const response = await fetch('/api/ask', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ question }),
      })
      setAnswer(response.ok ? await response.json() : { message: 'Something went wrong. Please try again.' })
    } catch {
      setAnswer({ message: 'Could not reach the server. Please try again.' })
    }
    setLoading(false)
  }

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
            onChange={(event) => setQuestion(event.target.value)}
          />
          <button disabled={loading || !question.trim()}>{loading ? 'Working…' : 'Ask'}</button>
        </div>
      </form>

      {examples.length > 0 && (
        <section aria-label="Example questions">
          <p>Example questions</p>
          <ul className="examples">
            {examples.map((example) => (
              <li key={example.question}>
                <button type="button" disabled={loading} onClick={() => setAnswer(example.answer)}>{example.question}</button>
              </li>
            ))}
          </ul>
        </section>
      )}

      <p className="visually-hidden" aria-live="polite">{answer?.message ?? answer?.headline ?? ''}</p>
      {answer?.message && <p className="message">{answer.message}</p>}
      {answer?.headline && (
        <article>
          <h2>{answer.headline}</h2>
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
                {answer.proof?.map((row) => (
                  <tr key={row.url}>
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
          {answer.summary && <p>{answer.summary}</p>}
          <p className="source">{answer.season && `Season ${answer.season}. `}Source: {answer.source}. {answer.data_as_of && `Data as of ${new Date(answer.data_as_of).toLocaleString()}. `}Links open the page on ESPN.</p>
        </article>
      )}
    </main>
  )
}
