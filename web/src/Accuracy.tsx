import { useEffect, useState } from 'react'

type Run = {
  id: number
  finished_at: string
  setup: string
  prompt_version: string
  passes: number
  cost_usd: number
} & Record<`${'verified' | 'computed'}_${'questions' | 'correct_pct' | 'wrong_pct'}`, number> &
  Record<`${'verified' | 'computed'}_bar_met`, boolean>

type Data = {
  runs: Run[]
  verdicts: { answer_type: string; correct: number; wrong: number; no_verdict: number }[]
}

const TYPES = ['verified', 'computed'] as const

export default function Accuracy({ load }: { load: (path: string) => Promise<Data | null> }) {
  const [data, setData] = useState<Data | null>(null)

  useEffect(() => {
    load('/api/admin/accuracy').then(setData).catch(() => {})
  }, [load])

  if (!data) return <p className="source">Loading…</p>

  return (
    <>
      <h2>Test runs</h2>
      <p>Bar: Verified at least 95% correct and 0% wrong. Computed at least 85% correct and at most 3% wrong.</p>
      <p className="source">Among setups that meet the bar, a gap under about 7 points is a tie and the cheaper setup wins.</p>
      {data.runs.length === 0 ? <p>None yet</p> : (
        <div className="table-scroll" role="region" aria-label="Test runs" tabIndex={0}>
          <table>
            <thead>
              <tr><th>Date</th><th>Setup</th><th>Prompt</th><th>Cost</th><th>Type</th><th>Questions</th><th>Correct</th><th>Wrong</th><th>Bar</th></tr>
            </thead>
            <tbody>
              {data.runs.flatMap((run) => TYPES.map((type) => (
                <tr key={`${run.id} ${type}`}>
                  <td>{new Date(run.finished_at).toLocaleString()}</td>
                  <td>{run.setup}</td>
                  <td>{run.prompt_version}</td>
                  <td>${run.cost_usd}</td>
                  <td>{type}</td>
                  <td>{run[`${type}_questions`]} × {run.passes}</td>
                  <td>{run[`${type}_correct_pct`]}%</td>
                  <td>{run[`${type}_wrong_pct`]}%</td>
                  <td>{run[`${type}_bar_met`] ? 'met' : 'missed'}</td>
                </tr>
              )))}
            </tbody>
          </table>
        </div>
      )}
      <h2>Live Verdicts, last 30 days</h2>
      {data.verdicts.length === 0 ? <p>No questions yet</p> : (
        <div className="table-scroll" role="region" aria-label="Live Verdicts" tabIndex={0}>
          <table>
            <thead>
              <tr><th>Type</th><th>Correct</th><th>Wrong</th><th>No Verdict</th></tr>
            </thead>
            <tbody>
              {data.verdicts.map((v) => (
                <tr key={v.answer_type}><td>{v.answer_type}</td><td>{v.correct}</td><td>{v.wrong}</td><td>{v.no_verdict}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  )
}
