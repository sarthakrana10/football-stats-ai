import './admin.css'
import { useCallback, useEffect, useState, type FormEvent } from 'react'
import Accuracy from './Accuracy.tsx'
import DataHealth from './DataHealth.tsx'
import Overview from './Overview.tsx'
import { STATUSES } from './statuses.ts'

type Question = {
  id: number
  asked_at: string
  question: string
  answer_status: string
  answer_type: string | null
  verdict: string | null
  flagged: boolean
  cost_usd: number
}

type Call = { step: string; model: string; input_tokens: number; output_tokens: number; cached_tokens?: number; cache_write_tokens?: number; cost_usd: number }

type Detail = Question & {
  failed_step: string | null
  verdict_note: string | null
  trace: {
    calls: Call[]
    request: Record<string, unknown> | null
    read_by?: 'code' | 'ai' | null
    times?: { connections: { to: string; ms: number }[]; names_ms: number; queries: { sql: string; ms: number }[] }
    rewritten?: string | null
    error: string | null
    answer: Record<string, unknown> | null
    sql?: string
    rejected?: { check: string; reason: string; query: string }[]
  } | null
}

const FILTERS = {
  status: ['needs review', 'all', ...Object.keys(STATUSES)],
  type: ['', 'verified', 'computed', 'declined'],
  verdict: ['', 'correct', 'wrong', 'none'],
}

function api(path: string, token: string, body?: unknown) {
  const auth = { Authorization: `Bearer ${token}` }
  if (body === undefined) return fetch(path, { headers: auth })
  return fetch(path, { method: 'POST', headers: { ...auth, 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
}

const PAGES: Record<string, string> = { '/admin/overview': 'Overview', '/admin/data-health': 'Data health', '/admin/accuracy': 'Accuracy' }

function jsonBlock(value: unknown) {
  return <pre className="table-scroll">{JSON.stringify(value, null, 2)}</pre>
}

export default function Admin() {
  const [token, setToken] = useState(() => sessionStorage.getItem('admin_token') ?? '')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [notice, setNotice] = useState('')
  const [filters, setFilters] = useState<Record<string, string>>({ status: 'needs review', type: '', verdict: '', since: '', until: '' })
  const [questions, setQuestions] = useState<Question[]>([])
  const [detail, setDetail] = useState<Detail | null>(null)
  const [note, setNote] = useState('')
  const [failed, setFailed] = useState(false)

  function read(response: Response) {
    if (response.status === 401) {
      sessionStorage.removeItem('admin_token')
      setToken('')
      setNotice('Your sign-in has expired. Please sign in again.')
    }
    return response.ok ? response.json() : null
  }

  const load = useCallback((path: string) => api(path, token).then((response) => {
    setFailed(!response.ok && response.status !== 401)
    return read(response)
  }).catch(() => {
    setFailed(true)
    return null
  }), [token])
  const nav = (
    <nav className="examples">
      <a href="/admin">Questions</a>
      <a href="/admin/overview">Overview</a>
      <a href="/admin/data-health">Data health</a>
      <a href="/admin/accuracy">Accuracy</a>
    </nav>
  )

  const page = PAGES[location.pathname.replace(/\/$/, '')]
  const query = new URLSearchParams(Object.entries(filters).filter(([, value]) => value)).toString()
  useEffect(() => {
    if (!token || page || detail) return
    api(`/api/admin/questions?${query}`, token).then(read).then((rows) => rows && setQuestions(rows)).catch(() => {})
  }, [token, query, page, detail])

  if (token && page) {
    return (
      <main>
        {nav}
        <h1>{page}</h1>
        {failed ? <p className="message" role="alert">This page couldn't load. Try again in a few minutes.</p>
          : page === 'Overview' ? <Overview load={load} /> : page === 'Accuracy' ? <Accuracy load={load} /> : <DataHealth load={load} />}
      </main>
    )
  }

  function open(id: number) {
    api(`/api/admin/questions/${id}`, token).then(read).then((row) => {
      if (!row) return
      setDetail(row)
      setNote(row.verdict_note ?? '')
    }).catch(() => {})
  }

  function act(action: string, body: unknown = {}) {
    if (!detail) return
    api(`/api/admin/questions/${detail.id}/${action}`, token, body).then(read).then((ok) => {
      setNotice(ok ? '' : "That didn't save. Try again.")
      if (ok) open(detail.id)
    }).catch(() => setNotice("That didn't save. Try again."))
  }

  function copyForTestSet() {
    if (!detail) return
    const text = JSON.stringify({ question: detail.trace?.rewritten ?? detail.question, answer: detail.trace?.answer }, null, 2)
    navigator.clipboard.writeText(text).then(() => setNotice('Copied for the test set.'), () => setNotice("Couldn't copy."))
  }

  async function signIn(event: FormEvent) {
    event.preventDefault()
    const response = await fetch('/api/admin/sign-in', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, password }),
    }).catch(() => null)
    if (!response?.ok) {
      setNotice(response?.status === 403 ? 'Wrong email or password.' : 'Something went wrong. Please try again.')
      return
    }
    const { token } = await response.json()
    sessionStorage.setItem('admin_token', token)
    setPassword('')
    setNotice('')
    setToken(token)
  }

  if (!token) {
    return (
      <main>
        <h1>Admin sign-in</h1>
        <form onSubmit={signIn}>
          <label htmlFor="email">Email</label>
          <div className="ask">
            <input id="email" type="email" autoComplete="username" value={email} onChange={(event) => setEmail(event.target.value)} />
          </div>
          <label htmlFor="password">Password</label>
          <div className="ask">
            <input id="password" type="password" autoComplete="current-password" value={password} onChange={(event) => setPassword(event.target.value)} />
            <button disabled={!email.trim() || !password}>Sign in</button>
          </div>
        </form>
        {notice && <p className="message" role="status">{notice}</p>}
      </main>
    )
  }

  if (detail) {
    const answer = detail.trace?.answer
    const times = detail.trace?.times
    return (
      <main>
        <button type="button" className="link" onClick={() => { setDetail(null); setNotice('') }}>Back to questions</button>
        <article>
          <h2>{detail.question}</h2>
          <p className="source">
            {new Date(detail.asked_at).toLocaleString()} · {detail.answer_status}
            {detail.failed_step && ` at ${detail.failed_step}`} · {detail.answer_type ?? 'no type'} · {detail.verdict ?? 'no verdict'}
            {detail.flagged && ' · flagged'} · ${detail.cost_usd}
          </p>
          {detail.verdict_note && <p>Note: {detail.verdict_note}</p>}
          <label htmlFor="note">Note (optional)</label>
          <div className="ask">
            <input id="note" value={note} onChange={(event) => setNote(event.target.value)} />
            <button type="button" onClick={() => act('verdict', { verdict: 'correct', note })}>Correct</button>
            <button type="button" onClick={() => act('verdict', { verdict: 'wrong', note })}>Wrong</button>
          </div>
          <p>
            {detail.flagged && <button type="button" onClick={() => act('clear-flag')}>Clear flag</button>}{' '}
            {answer ? <button type="button" onClick={copyForTestSet}>Copy for test set</button> : <span className="source">Copy for test set needs the Answer as shown, which is no longer in the trace.</span>}
          </p>
          {notice && <p className="message" role="status">{notice}</p>}
          {!detail.trace && <p>The trace has been removed.</p>}
          {detail.trace?.rewritten && <p>Rewritten as: {detail.trace.rewritten}</p>}
          {detail.trace?.read_by && <p>Read by: {detail.trace.read_by === 'ai' ? 'the AI' : 'code'}</p>}
          {typeof answer?.read_as === 'string' && <p>Read as: {answer.read_as}</p>}
          {Array.isArray(answer?.assumptions) && answer.assumptions.length > 0 && <p>Assumed: {answer.assumptions.join(', ')}</p>}
          <h3>Answer as shown</h3>
          {answer ? jsonBlock(answer) : <p>None</p>}
          <h3>Structured request</h3>
          {detail.trace?.request ? jsonBlock(detail.trace.request) : <p>None</p>}
          <h3>SQL</h3>
          {detail.trace?.sql ? <pre className="table-scroll">{detail.trace.sql}</pre> : <p>None</p>}
          <h3>Rejected queries</h3>
          {detail.trace?.rejected?.length ? jsonBlock(detail.trace.rejected) : <p>None</p>}
          <h3>AI calls</h3>
          <div className="table-scroll" role="region" aria-label="AI calls" tabIndex={0}>
            <table>
              <thead>
                <tr><th>Step</th><th>Model</th><th>Input</th><th>Output</th><th>Cached</th><th>Cache write</th><th>Cost</th></tr>
              </thead>
              <tbody>
                {detail.trace?.calls.map((call, i) => (
                  <tr key={i}>
                    <td>{call.step}</td><td>{call.model}</td><td>{call.input_tokens}</td><td>{call.output_tokens}</td>
                    <td>{call.cached_tokens ?? 0}</td><td>{call.cache_write_tokens ?? 0}</td><td>${call.cost_usd}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {times && <>
            <h3>Times</h3>
            <div className="table-scroll" role="region" aria-label="Times" tabIndex={0}>
              <table>
                <thead>
                  <tr><th>Part</th><th>Time</th></tr>
                </thead>
                <tbody>
                  {times.connections.map((c, i) => <tr key={`connection ${i}`}><td>Connecting ({c.to})</td><td>{c.ms} ms</td></tr>)}
                  <tr><td>Finding names, with their queries</td><td>{times.names_ms} ms</td></tr>
                  {times.queries.map((q, i) => <tr key={`query ${i}`}><td>{q.sql}</td><td>{q.ms} ms</td></tr>)}
                </tbody>
              </table>
            </div>
          </>}
          <h3>Error</h3>
          {detail.trace?.error ? <pre className="table-scroll">{detail.trace.error}</pre> : <p>None</p>}
        </article>
      </main>
    )
  }

  return (
    <main>
      {nav}
      <h1>Questions</h1>
      <form className="examples">
        {Object.entries(FILTERS).map(([name, options]) => (
          <label key={name}>
            {name[0].toUpperCase() + name.slice(1)}{' '}
            <select value={filters[name]} onChange={(event) => setFilters({ ...filters, [name]: event.target.value })}>
              {options.map((option) => <option key={option} value={option}>{option || 'any'}</option>)}
            </select>
          </label>
        ))}
        {['since', 'until'].map((name) => (
          <label key={name}>
            {name[0].toUpperCase() + name.slice(1)}{' '}
            <input type="date" value={filters[name]} onChange={(event) => setFilters({ ...filters, [name]: event.target.value })} />
          </label>
        ))}
      </form>
      <div className="table-scroll" role="region" aria-label="Questions" tabIndex={0}>
        <table>
          <thead>
            <tr><th>Asked</th><th>Question</th><th>Status</th><th>Type</th><th>Verdict</th><th>Flag</th><th>Cost</th></tr>
          </thead>
          <tbody>
            {questions.map((q) => (
              <tr key={q.id}>
                <td>{new Date(q.asked_at).toLocaleString()}</td>
                <td>
                  <button type="button" className="link" onClick={() => open(q.id)}>
                    {q.question}
                  </button>
                </td>
                <td>{q.answer_status}</td>
                <td>{q.answer_type ?? ''}</td>
                <td>{q.verdict ?? ''}</td>
                <td>{q.flagged ? '👎' : ''}</td>
                <td>${q.cost_usd}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {questions.length === 0 && <p className="source">No questions match.</p>}
    </main>
  )
}
