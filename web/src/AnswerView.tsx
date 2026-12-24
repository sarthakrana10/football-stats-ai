import { useEffect, useRef, useState } from 'react'

type Row = Record<string, string | number>
export type Option = { id: string; name: string; club?: string }
/** A name the visitor has to pick: the words as typed, every place they are at, and who they could mean. */
type Group = { written: string; at: [number, number][]; options: Option[] }

type Card = {
  say: string
  line?: string
  tab?: string
  number?: number
  unit?: string
  versus?: { name: string; value: number }[]
  strip?: { value: string | number; name: string; note: string; hit: boolean }[]
  bars?: { name: string; value: number }[]
  chips?: string[]
}

export type Answer = {
  message?: string
  headline?: string
  card?: Card
  proof?: Row[]
  answer_type?: string
  sql?: string
  coverage_note?: string
  cutoff_note?: string
  assumptions?: string[]
  season?: string
  source?: string
  data_as_of?: string | null
  candidates?: Group[]
  rephrasings?: string[]
  request?: Record<string, unknown>
  rewritten?: string
  names?: Record<string, string>
  question_id?: number
}

/** Asks about one name at a time, and hands over the picks after the last one. null is "None of these". */
function WhoWasMeant({ groups, onPick }: { groups: Group[]; onPick: (picks: (Option | null)[]) => void }) {
  const [picks, setPicks] = useState<(Option | null)[]>([])
  const heading = useRef<HTMLHeadingElement>(null)
  const group = groups[picks.length]

  // The button that was pressed is gone, so Tab goes on from the new question.
  useEffect(() => heading.current?.focus(), [picks])

  function pick(option: Option | null) {
    const next = [...picks, option]
    if (next.length === groups.length) onPick(next)
    else setPicks(next)
  }

  return (
    <>
      <h2 ref={heading} tabIndex={-1} aria-live="polite">Who did you mean by “{group.written}”?</h2>
      <div className="chips" key={picks.length}>
        {group.options.map((option) => (
          <button type="button" key={option.id} onClick={() => pick(option)}>{option.club ? `${option.name} (${option.club})` : option.name}</button>
        ))}
        <button type="button" onClick={() => pick(null)}>None of these</button>
      </div>
    </>
  )
}

function heading(column: string) {
  // The AI names a Computed Answer's columns, so "xg" and "expected_goals" both occur.
  const text = column.replaceAll('_', ' ').replace(/\b(?:x|expected )([ga])(?:oals|ssists)?\b/gi, (_, stat) => `x${stat.toUpperCase()}`)
  return /^x[GA]\b/.test(text) ? text : text[0].toUpperCase() + text.slice(1)
}

function Numbers({ rows }: { rows: Row[] }) {
  const columns = Object.keys(rows[0]).filter((key) => key !== 'url')
  const linked = columns.find((key) => typeof rows[0][key] === 'string')
  return (
    <div className="numbers" role="region" aria-label="The numbers" tabIndex={0}>
      <table>
        <thead><tr>{columns.map((key) => <th key={key}>{heading(key)}</th>)}</tr></thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={i}>
              {columns.map((key) => <td key={key}>{key === linked && row.url ? <a href={String(row.url)} target="_blank" rel="noreferrer">{row[key]}</a> : row[key]}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function Bars({ bars }: { bars: { name: string; value: number }[] }) {
  const [all, setAll] = useState(false)
  const longest = Math.max(...bars.map((bar) => bar.value), 1)
  return (
    <>
      <ol className="bars">
        {(all ? bars : bars.slice(0, 5)).map((bar, i) => (
          <li key={i}><span>{bar.name}</span><i style={{ width: `${(bar.value / longest) * 100}%` }} /><b>{bar.value}</b></li>
        ))}
      </ol>
      {!all && bars.length > 5 && <button type="button" className="quiet" onClick={() => setAll(true)}>Show all {bars.length}</button>}
    </>
  )
}

export default function AnswerView({ answer, onPick, onAsk }: {
  answer: Answer
  onPick: (picks: (Option | null)[]) => void
  onAsk: (question: string) => void
}) {
  const [flagged, setFlagged] = useState(false)

  if (answer.candidates) return <WhoWasMeant groups={answer.candidates} onPick={onPick} />
  if (answer.message) {
    return (
      <>
        <h2>{answer.message}</h2>
        {answer.rephrasings && (
          <div className="chips">{answer.rephrasings.map((question) => <button type="button" key={question} onClick={() => onAsk(question)}>{question}</button>)}</div>
        )}
      </>
    )
  }

  const card = answer.card ?? { say: answer.headline ?? '' }
  const proof = answer.proof ?? []
  // An Everyday word's label is the only one written with an equals sign.
  const meaning = answer.assumptions?.find((label) => label.includes(' = '))?.replace(' = ', ' means ')
  const updated = answer.data_as_of && new Date(answer.data_as_of).toLocaleString([], { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })

  function flag() {
    fetch('/api/feedback', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question_id: answer.question_id }),
    }).then((response) => { if (response.ok) setFlagged(true) }).catch(() => {})
  }

  return (
    <>
      <section className="result">
        {card.versus && (
          <div className="score">
            {card.versus.map((side) => <div key={side.name}><b>{side.value}</b><span>{side.name}</span></div>)}
          </div>
        )}
        {card.number !== undefined && <div className="number"><b data-long={String(card.number).length > 3 || undefined}>{card.number}</b><span>{card.unit}</span></div>}
        <div className="say">
          <h2>{card.say}</h2>
          {card.line && <p>{card.line}</p>}
          {answer.coverage_note && <p>{answer.coverage_note}</p>}
        </div>
      </section>
      {card.strip && card.strip.length > 1 && (
        <ol className="strip">
          {card.strip.map((game, i) => <li key={i} data-hit={game.hit || undefined}><b>{game.value}</b><span>{game.name}</span><small>{game.note}</small></li>)}
        </ol>
      )}
      {card.bars && <Bars bars={card.bars} />}
      {proof.length > 0 && (
        <details open={answer.answer_type === 'computed' && proof.length > 1}>
          <summary>See the numbers behind this</summary>
          {meaning && <p>{meaning}.</p>}
          <Numbers rows={proof} />
          {answer.cutoff_note && <p>{answer.cutoff_note}</p>}
        </details>
      )}
      <p className="foot">
        {answer.season && `Season ${answer.season}. `}From {answer.source ?? 'ESPN'}{updated && `, updated ${updated}`}.{' '}
        {answer.question_id && (flagged ? 'Thanks, we’ll check this answer.' : <button type="button" className="quiet" onClick={flag}>Wrong answer?</button>)}
      </p>
    </>
  )
}
