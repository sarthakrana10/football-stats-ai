import { expect, test } from '@playwright/test'
import { clubColour, KITS } from '../src/clubs.ts'

function light(hex: string) {
  const full = hex.length === 4 ? hex.slice(1).replace(/./g, '$&$&') : hex.slice(1)
  const [r, g, b] = [0, 2, 4].map((at) => parseInt(full.slice(at, at + 2), 16) / 255).map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4))
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}

test('text is easy to read on every club colour', () => {
  const hard = Object.keys(KITS).filter((club) => {
    const { colour, darkText } = clubColour(club)
    const [low, high] = [light(colour), light(darkText ? '#14181a' : '#fff')].sort((a, b) => a - b)
    return (high + 0.05) / (low + 0.05) < 4.5
  })
  expect(hard).toEqual([])
})
