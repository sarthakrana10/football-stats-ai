import { useId } from 'react'
import { kit } from './clubs.ts'

export function Shirt({ club }: { club: string | null }) {
  const id = useId()
  const [body, sleeves, striped] = kit(club)
  return (
    <svg className="shirt" viewBox="0 0 120 110" aria-hidden="true">
      <clipPath id={id}><path d="M36 10 Q60 26 84 10 L92 13 L92 104 L28 104 L28 13Z" /></clipPath>
      <path d="M34 11 L6 34 L19 54 L31 45Z M86 11 L114 34 L101 54 L89 45Z" fill={sleeves} />
      <g clipPath={`url(#${id})`}>
        <rect width="120" height="110" fill={body} />
        {striped && [36, 56, 76].map((x) => <rect key={x} x={x} width="9" height="110" fill={sleeves} />)}
      </g>
      <path d="M36 10 Q60 26 84 10 L114 34 L101 54 L92 46 L92 104 L28 104 L28 46 L19 54 L6 34Z M36 10 Q60 34 84 10" fill="none" stroke="#14181a" strokeWidth="3" strokeLinejoin="round" />
    </svg>
  )
}

export const Pitch = () => (
  <svg className="pitch" viewBox="0 0 1000 1000" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
    <path d="M0 500H1000" /><circle cx="500" cy="500" r="210" /><circle cx="500" cy="500" r="5" />
  </svg>
)

export const House = () => (
  <svg className="house" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2.5 1.5 12H5v9.5h5V15h4v6.5h5V12h3.5Z" fill="currentColor" /></svg>
)

export const Cross = () => (
  <svg viewBox="0 0 12 12" aria-hidden="true"><path d="M2 2 10 10M10 2 2 10" stroke="currentColor" strokeWidth="2" strokeLinecap="round" /></svg>
)
