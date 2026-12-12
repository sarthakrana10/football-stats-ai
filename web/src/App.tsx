import { useState, type FormEvent } from 'react'

type Row = {
  date: string
  competition: string
  opponent: string
  score: string
  goals: number
  assists: number
  url: string
}

type Answer = {
  message?: string
  headline?: string
  proof?: Row[]
  summary?: string | null
  source?: string
}

export default function App() {
  const [question, setQuestion] = useState('')
  const [answer, setAnswer] = useState<Answer | null>(null)
  const [loading, setLoading] = useState(false)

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

      <div aria-live="polite" aria-atomic="true">
        {answer?.message && <p className="message">{answer.message}</p>}
        {answer?.headline && (
          <article>
            <h2>{answer.headline}</h2>
            <div className="table-scroll" role="region" aria-label="Proof table" tabIndex={0}>
              <table>
                <thead>
                  <tr>
                    <th>Date</th>
                    <th>Competition</th>
                    <th>Opponent</th>
                    <th>Score</th>
                    <th>Goals</th>
                    <th>Assists</th>
                  </tr>
                </thead>
                <tbody>
                  {answer.proof?.map((row) => (
                    <tr key={row.url}>
                      <td>
                        <a href={row.url} target="_blank" rel="noreferrer">{row.date}</a>
                      </td>
                      <td>{row.competition}</td>
                      <td>{row.opponent}</td>
                      <td>{row.score}</td>
                      <td>{row.goals}</td>
                      <td>{row.assists}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {answer.summary && <p>{answer.summary}</p>}
            <p className="source">Source: {answer.source}. Each date links to the match on ESPN.</p>
          </article>
        )}
      </div>
    </main>
  )
}
