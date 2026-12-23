import { expect, type Page } from '@playwright/test'

export type Sent = Record<string, unknown>

export const goals = {
  headline: 'Ann Bee (Arsenal): 3 goals this season (3 Premier League)', answer_type: 'verified', read_as: 'Player season stat: Ann Bee', assumptions: ['Season: 2026/27'],
  card: { say: 'Ann Bee has 3 goals this season.', number: 3, unit: 'goals', tab: 'Bee goals', chips: ['And assists?', 'And in his last 5 games?'] },
  proof: [{ date: '2026-12-01', opponent: 'Chelsea (H)', goals: 3, url: 'https://example.com/game' }],
  season: '2026/27', source: 'ESPN', data_as_of: '2026-12-23T00:00:00Z', question_id: 7,
  request: { query: 'player_season_stat', player: 'Ann Bee', stat: 'goals' },
}

const NAMES = [
  ['p1', 'Cole Palmer', 'Chelsea'], ['p2', 'Rasmus Højlund', 'Napoli'], ['x1', 'Ann Bee', 'Arsenal'], ['t1', 'Arsenal', null], ['p3', 'Ashley Cole', 'Chelsea'],
  ['t2', 'Tottenham Hotspur', null, ['spurs']], ['p4', 'Andy Cole', 'Fulham'], ['p5', 'Cole Un', 'Burnley'], ['p6', 'Cole Deux', 'Burnley'], ['p7', 'Cole Trois', 'Burnley'], ['p8', 'Ashley Young', 'Everton'],
  ['p9', 'Rodri', 'Manchester City'], ['p10', 'Pascal Groß', 'Brighton & Hove Albion'], ['p11', 'Rodrigo Bentancur', 'Tottenham Hotspur'],
]

/** Opens the page with made-up server replies and returns every question sent. */
export async function open(page: Page, reply: (body: Sent) => unknown = () => goals, { examples = [] as unknown[], names = NAMES as unknown } = {}) {
  const sent: Sent[] = []
  await page.route('**/api/**', (route) => route.fulfill({ json: [] }))
  await page.route('**/api/examples', (route) => route.fulfill({ json: examples }))
  await page.route('**/api/names', (route) => (names === 'error' ? route.fulfill({ status: 500 }) : route.fulfill({ json: names })))
  await page.route('**/api/ask', async (route) => {
    const body = route.request().postDataJSON()
    sent.push(body)
    const answer = await reply(body)
    // The page may have cancelled the question by now.
    await (answer === 'down' ? route.abort() : answer === 'error' ? route.fulfill({ status: 500 }) : route.fulfill({ json: answer })).catch(() => {})
  })
  const loaded = page.waitForResponse('**/api/names')
  await page.goto('/')
  await loaded
  await expect(page.getByRole('combobox')).toBeVisible()
  return sent
}

export const sentence = (page: Page) => page.getByRole('heading', { level: 2 })
