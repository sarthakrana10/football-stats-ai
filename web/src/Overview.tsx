import { useEffect, useState, type ReactNode } from 'react'

type Day = { day: string } & Record<string, number>

type Data = {
  questions_7d: number
  answered_pct: number | null
  needs_review: number
  spend: { today: number; week: number; total: number }
  last_sync: string | null
  days: Day[]
}

const STATUSES = { answered: '#2f855a', declined: '#7d8fb8', "couldn't verify": '#d69e2e', 'no data': '#a0aec0', errored: '#c53030' }

export default function Overview({ load }: { load: (path: string) => Promise<Data | null> }) {
  const [data, setData] = useState<Data | null>(null)

  useEffect(() => {
    load('/api/admin/overview').then(setData).catch(() => {})
  }, [load])

  if (!data) return <p className="source">Loading…</p>
  const most = Math.max(1, ...data.days.map((d) => Object.keys(STATUSES).reduce((sum, s) => sum + d[s], 0)))
  const tiles: [string, ReactNode][] = [
    ['Questions, last 7 days', data.questions_7d],
    ['Answered, last 7 days', data.answered_pct === null ? '–' : `${data.answered_pct}%`],
    ['Needs review', <a key="review" href="/admin">{data.needs_review}</a>],
    ['Spend today / 7 days / total', `$${data.spend.today} / $${data.spend.week} / $${data.spend.total}`],
    ['Last sync', <a key="sync" href="/admin/data-health">{data.last_sync ? new Date(data.last_sync).toLocaleString() : 'never'}</a>],
  ]

  return (
    <>
      <div className="examples">
        {tiles.map(([label, value]) => (
          <div key={label} className="message">
            <div className="source">{label}</div>
            <strong>{value}</strong>
          </div>
        ))}
      </div>
      <h2>Questions per day, last 30 days</h2>
      <div className="examples">
        {Object.entries(STATUSES).map(([status, color]) => (
          <span key={status} className="source"><span style={{ color }}>■</span> {status}</span>
        ))}
      </div>
      <div style={{ display: 'flex', alignItems: 'flex-end', gap: 2, height: 160 }}>
        {data.days.map((d) => (
          <div
            key={d.day}
            role="img"
            aria-label={`${d.day}: ${Object.keys(STATUSES).map((s) => `${d[s]} ${s}`).join(', ')}`}
            title={`${d.day}: ${Object.keys(STATUSES).map((s) => `${d[s]} ${s}`).join(', ')}`}
            style={{ flex: 1, display: 'flex', flexDirection: 'column-reverse', height: '100%' }}
          >
            {Object.entries(STATUSES).map(([s, color]) => (
              <div key={s} style={{ height: `${(100 * d[s]) / most}%`, background: color }} />
            ))}
          </div>
        ))}
      </div>
      <p className="source">{data.days[0]?.day} to {data.days.at(-1)?.day} (UTC)</p>
    </>
  )
}
