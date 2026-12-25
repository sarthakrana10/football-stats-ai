import { useLayoutEffect, useRef, useState, type ChangeEvent, type FormEvent, type KeyboardEvent } from 'react'
import { suggest, type Name } from './clubs.ts'
import { Shirt } from './drawings.tsx'

const LONGEST = 300

/** The id of each full name that was picked, or null for words that were "None of these". */
export type Chosen = Record<string, string | null>

type Props = {
  names: Name[]
  placeholder: string
  working?: boolean
  opensUp?: boolean
  onAsk: (question: string, chosen: Chosen) => void
}

export default function AskBox({ names, placeholder, working = false, opensUp = false, onAsk }: Props) {
  const [text, setText] = useState('')
  const [cursor, setCursor] = useState(0)
  const [picked, setPicked] = useState<Name[]>([])
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(0)
  /** The box as it was before a pick, until another key is pressed. */
  const [undo, setUndo] = useState<{ text: string; cursor: number; picked: Name[] } | null>(null)
  const input = useRef<HTMLInputElement>(null)
  const moveTo = useRef<number>(null)

  useLayoutEffect(() => {
    if (moveTo.current === null) return
    input.current?.focus()
    input.current?.setSelectionRange(moveTo.current, moveTo.current)
    moveTo.current = null
  })

  const chosen = picked.filter(([, name]) => text.includes(name))
  const before = text.slice(0, cursor)
  const match = chosen.some(([, name]) => before.trimEnd().endsWith(name)) ? { found: [], length: 0 } : suggest(before, names)
  const options = open ? match.found : []

  function send(question: string) {
    if (!question || working) return
    onAsk(question, Object.fromEntries(chosen.map(([id, name]) => [name, id])))
    setText('')
    setPicked([])
    setUndo(null)
    setOpen(false)
  }

  function pick(option: Name) {
    const start = text.slice(0, cursor - match.length) + option[1] + ' '
    const rest = text.slice(cursor).trimStart()
    if (start.length + rest.length > LONGEST) return setOpen(false)
    setUndo({ text, cursor, picked: chosen })
    setPicked([...chosen, option])
    setText(start + rest)
    setCursor(start.length)
    setOpen(false)
    moveTo.current = start.length
  }

  function onChange({ target, nativeEvent }: ChangeEvent<HTMLInputElement>) {
    // Phone keyboards don't report which key was pressed, so Backspace is read from the change itself.
    const deleted = (nativeEvent as InputEvent).inputType?.startsWith('delete')
    setUndo(null)
    if (undo && deleted) {
      setText(undo.text)
      setCursor(undo.cursor)
      setPicked(undo.picked)
      moveTo.current = undo.cursor
      return
    }
    setText(target.value)
    // An edited name has to be picked again, even if it is typed back as it was.
    setPicked(picked.filter(([, name]) => target.value.includes(name)))
    setCursor(target.selectionStart ?? target.value.length)
    setActive(0)
    if (!deleted) setOpen(true)
  }

  function onKeyDown(event: KeyboardEvent) {
    const { key } = event
    if (key !== 'Backspace' && key !== 'Unidentified') setUndo(null)
    // Holding Enter down must not pick a player and then send the question.
    if (key === 'Enter' && event.repeat) return event.preventDefault()
    if (!options.length) return
    if (key === 'ArrowDown') setActive((active + 1) % options.length)
    else if (key === 'ArrowUp') setActive(active < 1 ? options.length - 1 : active - 1)
    else if (key === 'Enter' || (key === 'Tab' && !event.shiftKey)) pick(options[active])
    else if (key === 'Escape') setOpen(false)
    else return
    event.preventDefault()
  }

  return (
    <form className="ask" data-up={opensUp || undefined} data-working={working || undefined} onSubmit={(event: FormEvent) => { event.preventDefault(); send(text.trim()) }}>
      <input
        ref={input}
        value={text}
        maxLength={LONGEST}
        disabled={working}
        autoComplete="off"
        autoCapitalize="off"
        spellCheck={false}
        enterKeyHint="send"
        role="combobox"
        aria-label={placeholder}
        aria-autocomplete="list"
        aria-expanded={options.length > 0}
        aria-controls="suggestions"
        aria-activedescendant={options.length ? `suggestion-${active}` : undefined}
        placeholder={placeholder}
        onChange={onChange}
        onKeyDown={onKeyDown}
        onBlur={() => setOpen(false)}
      />
      <button className="go" disabled={working || !text.trim()}>Ask</button>
      <ul id="suggestions" role="listbox" aria-label="Suggestions" hidden={!options.length} onMouseDown={(event) => event.preventDefault()}>
        {options.map((option, i) => (
          <li key={option[0] + option[1]} id={`suggestion-${i}`} role="option" aria-selected={i === active} onClick={() => pick(option)}>
            <Shirt club={option[2] ?? option[1]} />
            <span><b>{option[1]}</b><small>{option[2] ?? 'Team'}</small></span>
          </li>
        ))}
      </ul>
    </form>
  )
}
