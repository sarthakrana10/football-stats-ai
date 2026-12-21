import { useEffect, useState } from 'react'

type Run = { started: string; finished: string; passed: boolean; message: string | null }

type Health = {
  competitions: { competition: string; last_synced: string | null; backlog: number }[]
  last_sync: Run | null
  last_correction: Run | null
  last_export: Run | null
  database_bytes: number
  database_limit_bytes: number
  health: { status: string; reason?: string }
}

function when(time: string | null) {
  return time ? new Date(time).toLocaleString() : 'never'
}

function RunStatus({ title, run }: { title: string; run: Run | null }) {
  return (
    <>
      <h3>{title}</h3>
      {run ? (
        <>
          <p>{when(run.finished)} · {run.passed ? 'passed' : 'failed'}</p>
          {run.message && <pre className="table-scroll">{run.message}</pre>}
        </>
      ) : <p>None yet</p>}
    </>
  )
}

export default function DataHealth() {
  const [data, setData] = useState<Health | null>(null)

  useEffect(() => {
    const token = sessionStorage.getItem('admin_token')
    if (!token) {
      location.assign('/admin')
      return
    }
    fetch('/api/admin/data-health', { headers: { Authorization: `Bearer ${token}` } }).then((response) => {
      if (response.status === 401) {
        sessionStorage.removeItem('admin_token')
        location.assign('/admin')
      }
      return response.ok ? response.json() : null
    }).then((body) => body && setData(body)).catch(() => {})
  }, [])

  const mb = (bytes: number) => Math.round(bytes / 1024 / 1024)

  return (
    <main>
      <p><a href="/admin">Questions</a></p>
      <h1>Data health</h1>
      {!data ? <p className="source">Loading…</p> : (
        <>
          <h3>Live checks</h3>
          <p>{data.health.status === 'ok' ? 'Database answers and the last sync is under 3 hours old.' : data.health.reason}</p>
          <h3>Last sync per competition</h3>
          <div className="table-scroll" role="region" aria-label="Competitions" tabIndex={0}>
            <table>
              <thead>
                <tr><th>Competition</th><th>Last synced</th><th>Detailed stats backlog</th></tr>
              </thead>
              <tbody>
                {data.competitions.map((c) => (
                  <tr key={c.competition}><td>{c.competition}</td><td>{when(c.last_synced)}</td><td>{c.backlog} matches</td></tr>
                ))}
              </tbody>
            </table>
          </div>
          <RunStatus title="Last sync" run={data.last_sync} />
          <RunStatus title="Last nightly correction" run={data.last_correction} />
          <RunStatus title="Last weekly export" run={data.last_export} />
          <h3>Database size</h3>
          <p>{mb(data.database_bytes)} MB of {mb(data.database_limit_bytes)} MB</p>
        </>
      )}
    </main>
  )
}
