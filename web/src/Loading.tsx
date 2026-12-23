import { useEffect, useState } from 'react'

export default function Loading() {
  const [slow, setSlow] = useState(false)
  useEffect(() => {
    const timer = setTimeout(() => setSlow(true), 6500)
    return () => clearTimeout(timer)
  }, [])
  return (
    <p className="loading" role="status">
      <i aria-hidden="true" />{slow ? 'Still working, this one takes a little longer' : 'Working on it'}
    </p>
  )
}
