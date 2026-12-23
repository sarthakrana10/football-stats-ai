import { expect, test, type Page } from '@playwright/test'
import { goals, open, sentence } from './helpers.ts'

const computed = {
  ...goals, answer_type: 'computed', sql: 'select 1', question_id: 8, request: { query: 'none' },
  card: { say: 'Ann Bee leads the way.' }, proof: [{ player: 'Ann Bee', goals: 3 }, { player: 'Cy Dee', goals: 1 }],
}
const candidates = [{ slot: 'player', options: [{ id: 'x3', name: 'Zed Bee', club: 'Everton' }, { id: 'x2', name: 'Al Bee', club: 'Chelsea' }] }]

async function ask(page: Page, question: string) {
  await page.getByRole('combobox').fill(question)
  await page.getByRole('button', { name: 'Ask', exact: true }).click()
}

const tabs = (page: Page) => page.locator('.tab')
const home = (page: Page) => page.getByRole('button', { name: 'Soccer Stats, home' })

test('an Answer is a sentence and a big number, with technical detail hidden and the numbers one tap away', async ({ page }) => {
  await open(page)
  await ask(page, 'ann goals')
  await expect(sentence(page)).toHaveText('Ann Bee has 3 goals this season.')
  await expect(page.locator('.number')).toHaveText('3goals')
  await expect(page.locator('main')).toContainText('Season 2026/27. From ESPN, updated')
  await expect(page.locator('main')).not.toContainText(/read as|verified|this season\b(?!\.)/i)
  await expect(page.getByRole('table')).toBeHidden()
  await page.getByText('See the numbers behind this').click()
  await expect(page.getByRole('link', { name: '2026-12-01' })).toBeVisible()
})

test('a Computed Answer with several rows starts with the numbers open and shows no label or query', async ({ page }) => {
  await open(page, () => computed)
  await ask(page, 'who leads')
  await expect(page.getByRole('table')).toBeVisible()
  await expect(page.locator('main')).not.toContainText(/computed|select 1/i)
})

test('the page takes the colour of the player named, not of one whose name is part of his', async ({ page }) => {
  await open(page, () => ({ ...computed, headline: 'Rodrigo Bentancur has 3 goals away', proof: [{ goals: 3 }] }))
  await ask(page, 'bentancur away')
  await expect(sentence(page)).toBeVisible()
  await expect(page.locator('.site')).toHaveAttribute('style', '--club: #131f45;')
})

test('an Example question stored without a Card shows its headline, with no wrong answer link', async ({ page }) => {
  await open(page, undefined, { examples: [{ question: 'Old example', answer: { headline: 'Ann Bee: 3 goals', proof: goals.proof, source: 'ESPN' } }] })
  await page.getByRole('button', { name: 'Old example' }).click()
  await expect(sentence(page)).toHaveText('Ann Bee: 3 goals')
  await expect(page.getByText('Wrong answer?')).toHaveCount(0)
})

test('"Wrong answer?" flags the question', async ({ page }) => {
  await open(page)
  await ask(page, 'ann goals')
  const flagged = page.waitForRequest('**/api/feedback')
  await page.getByRole('button', { name: 'Wrong answer?' }).click()
  expect((await flagged).postDataJSON()).toEqual({ question_id: 7 })
  await expect(page.getByText('we’ll check this answer')).toBeVisible()
})

test('follow-ups open a tab with up to three earlier questions; a question from home starts fresh and keeps the tabs', async ({ page }) => {
  const sent = await open(page, (body) => (body.question === 'And assists?' ? { ...goals, rewritten: 'Ann Bee assists' } : goals))
  await ask(page, 'ann goals')
  await page.getByRole('button', { name: 'And assists?' }).click()
  await expect(tabs(page)).toHaveCount(2)
  await expect(sentence(page)).toBeVisible()
  await ask(page, 'and last season?')
  await expect(sentence(page)).toBeVisible()
  const headline = 'Ann Bee has 3 goals this season.'
  expect(sent[1]).toMatchObject({ question: 'And assists?', earlier: [{ question: 'ann goals', headline }], follow_up_of: 7 })
  expect(sent[2]).toMatchObject({ earlier: [{ question: 'ann goals', headline }, { question: 'Ann Bee assists', headline }] })
  for (const question of ['three', 'four']) {
    await ask(page, question)
    await expect(sentence(page)).toBeVisible()
  }
  expect((sent[4].earlier as { question: string }[]).map((turn) => turn.question)).toEqual(['Ann Bee assists', 'and last season?', 'three'])
  await home(page).click()
  await expect(tabs(page)).toHaveCount(5)
  await ask(page, 'cy goals')
  await expect(sentence(page)).toBeVisible()
  expect(sent[5]).not.toHaveProperty('earlier')
})

test('a suggested rephrasing is asked as a new question', async ({ page }) => {
  const sent = await open(page, (body) => (body.question === 'who is underrated' ? { message: 'That is an opinion.', rephrasings: ['Most goals per shot', 'Most goals per 90'] } : goals))
  await ask(page, 'ann goals')
  await expect(sentence(page)).toBeVisible()
  await ask(page, 'who is underrated')
  await page.getByRole('button', { name: 'Most goals per shot' }).click()
  await expect(tabs(page)).toHaveCount(3)
  await expect(sentence(page)).toHaveText('Ann Bee has 3 goals this season.')
  expect(sent[2]).not.toHaveProperty('earlier')
})

test('closing a loading tab drops its reply', async ({ page }) => {
  let finish = () => {}
  const late = new Promise<void>((resolve) => { finish = resolve })
  await open(page, async () => { await late; return goals })
  await ask(page, 'slow one')
  await expect(page.getByRole('status')).toHaveText('Working on it')
  await page.getByRole('button', { name: 'Close slow one' }).click()
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
  finish()
  await page.waitForTimeout(300)
  await expect(tabs(page)).toHaveCount(0)
  await expect(sentence(page)).toHaveCount(0)
})

test('the loading line changes after 6.5 seconds', async ({ page }) => {
  await page.clock.install()
  await open(page, () => new Promise(() => {}))
  await ask(page, 'slow one')
  await expect(page.getByRole('status')).toHaveText('Working on it')
  await page.clock.fastForward(6600)
  await expect(page.getByRole('status')).toHaveText('Still working, this one takes a little longer')
})

test('a server error and a lost connection show a plain message', async ({ page }) => {
  await open(page, (body) => (body.question === 'one' ? 'error' : 'down'))
  await ask(page, 'one')
  await expect(sentence(page)).toHaveText('Something went wrong. Please try again.')
  await ask(page, 'two')
  await expect(sentence(page)).toHaveText('Could not reach the server. Please try again.')
})

test('the loading circle stays still for people who ask for less motion', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await open(page, () => new Promise(() => {}))
  await ask(page, 'slow one')
  await expect(page.locator('.loading i')).toHaveCSS('animation-name', 'none')
})

test('on a phone only the open tab shows its close button', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await open(page)
  await ask(page, 'one')
  await ask(page, 'two')
  await expect(tabs(page)).toHaveCount(2)
  await expect(page.locator('.close:visible')).toHaveCount(1)
  await expect(page.locator('[aria-current=true] .close')).toBeVisible()
})

test('an Everyday word is explained with the numbers, and no other Assumption label shows', async ({ page }) => {
  await open(page, () => ({ ...goals, assumptions: ['Season: 2026/27', 'Best finisher = goals per shot', 'All competitions'] }))
  await ask(page, 'best finisher')
  await expect(page.getByText('Best finisher means goals per shot')).toBeHidden()
  await page.getByText('See the numbers behind this').click()
  await expect(page.getByText('Best finisher means goals per shot')).toBeVisible()
  await expect(page.locator('main')).not.toContainText(/All competitions|Season:/)
})

test('an Answer without an Everyday word has no such line', async ({ page }) => {
  await open(page)
  await ask(page, 'ann goals')
  await page.getByText('See the numbers behind this').click()
  await expect(page.locator('details')).not.toContainText('means')
})

test('"Not who you meant?" lists players in the server’s order and replaces the Answer in the same tab', async ({ page }) => {
  const sent = await open(page, (body) => (body.picks ? { ...goals, card: { say: 'Zed Bee has no goals.' } } : { ...goals, candidates }))
  await ask(page, 'bee goals')
  await page.getByRole('button', { name: 'Not who you meant?' }).click()
  await expect(page.locator('main .chips button')).toHaveText(['Zed Bee (Everton)', 'Al Bee (Chelsea)'])
  await page.getByRole('button', { name: 'Zed Bee (Everton)' }).click()
  await expect(sentence(page)).toHaveText('Zed Bee has no goals.')
  await expect(tabs(page)).toHaveCount(1)
  expect(sent[1]).toMatchObject({ picks: { player: 'x3' }, request: goals.request })
})

test('the page shows how a follow-up was read, and nothing for a question that stood alone', async ({ page }) => {
  await open(page, (body) => (body.earlier ? { ...goals, rewritten: 'Ann Bee goals last season' } : goals))
  await ask(page, 'ann goals')
  await expect(sentence(page)).toBeVisible()
  await expect(page.getByText('Answering')).toHaveCount(0)
  await ask(page, 'last season?')
  await expect(page.getByText('Answering: Ann Bee goals last season')).toBeVisible()
})

test('picking another player keeps the rewritten question and is not a turn of its own', async ({ page }) => {
  const guessed = { ...computed, candidates: [{ ...candidates[0], slot: 'Bee' }] }
  const sent = await open(page, (body) => ({ ...guessed, ...(body.earlier || body.rewritten ? { rewritten: 'Bee away goals' } : {}) }))
  await ask(page, 'bee goals')
  await expect(sentence(page)).toBeVisible()
  await ask(page, 'away?')
  await page.getByRole('button', { name: 'Not who you meant?' }).click()
  await page.getByRole('button', { name: 'Zed Bee (Everton)' }).click()
  await expect(sentence(page)).toBeVisible()
  expect(sent[2]).toMatchObject({ question: 'away?', rewritten: 'Bee away goals', chosen: { Bee: 'x3' } })
  expect(sent[2]).not.toHaveProperty('earlier')
  await ask(page, 'and assists?')
  await expect.poll(() => sent.length).toBe(4)
  expect(sent[3]).toMatchObject({ chosen: { Bee: 'x3' }, earlier: [{ question: 'bee goals' }, { question: 'Bee away goals' }] })
})
