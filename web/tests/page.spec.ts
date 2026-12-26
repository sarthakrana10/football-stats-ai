import { expect, test, type Page } from '@playwright/test'
import { goals, open, sentence } from './helpers.ts'

const computed = {
  ...goals, answer_type: 'computed', sql: 'select 1', question_id: 8, request: { query: 'none' },
  card: { say: 'Ann Bee leads the way.' }, proof: [{ player: 'Ann Bee', goals: 3 }, { player: 'Cy Dee', goals: 1 }],
}
const bee = { written: 'bee', at: [[0, 3]], options: [{ id: 'x3', name: 'Zed Bee', club: 'Everton' }, { id: 'x2', name: 'Al Bee', club: 'Chelsea' }] }
const arsenal = { written: 'gunners', at: [[7, 14]], options: [{ id: 't1', name: 'Arsenal' }] }
const asked = (...candidates: unknown[]) => ({ message: 'Who did you mean?', candidates })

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

test('xG and xA keep their names in the headings of both kinds of Answer, and other headings start with a capital', async ({ page }) => {
  const proofs = [
    { ...goals, proof: [{ date: '2026-12-01', 'shots on target': 2, xG: 0.5, xA: 0.1 }] },
    { ...computed, proof: [{ player: 'Ann Bee', xg: 3.2, xa_per90: 0.2, total_xg: 4, expected_assists: 1, xg_per90: 0.4 }] },
  ]
  await open(page, () => proofs.shift())
  const headings = page.locator('th')
  await ask(page, 'ann xg')
  await expect(headings).toHaveText(['Date', 'Shots on target', 'xG', 'xA'])
  await ask(page, 'who leads')
  await expect(headings).toHaveText(['Player', 'xG', 'xA per90', 'Total xG', 'xA', 'xG per90'])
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

test('the season button asks the same question for all five seasons, with the picked player kept', async ({ page }) => {
  const all = 'What about all five seasons?'
  const five = { ...goals, rewritten: 'Ann Bee goals in all five seasons', card: { say: 'Ann Bee has 11 goals in the last five seasons.', chips: ['And assists?'] } }
  const sent = await open(page, (body) => (body.question === all ? five : { ...goals, names: { Arsenal: 't1' }, card: { ...goals.card, chips: [all, 'And in his last 5 games?'] } }))
  await page.getByRole('combobox').fill('goals by ann')
  await page.getByRole('option').first().click()
  await page.getByRole('button', { name: 'Ask', exact: true }).click()
  await expect(page.locator('.dock .chips button').first()).toHaveText(all)
  await page.getByRole('button', { name: all }).click()
  await expect(sentence(page)).toHaveText('Ann Bee has 11 goals in the last five seasons.')
  await expect(page.getByText('Answering: Ann Bee goals in all five seasons')).toBeVisible()
  await expect(page.locator('.dock .chips button')).toHaveText(['And assists?'])
  expect(sent[1]).toMatchObject({ question: all, earlier: [{ question: 'goals by Ann Bee' }], follow_up_of: 7, known: { 'Ann Bee': 'x1', Arsenal: 't1' } })
})

test('a player who has not played this season has a button for all five seasons, with the picked player kept', async ({ page }) => {
  const all = 'What about all five seasons?'
  const text = "Ann Bee hasn't played this season."
  const five = { ...goals, rewritten: 'Ann Bee goals in all five seasons', card: { say: 'Ann Bee has 11 goals in the last five seasons.' } }
  const sent = await open(page, (body) => (body.question === all ? five : { message: text, card: { say: text, chips: [all] }, request: goals.request, names: { 'Ann Bee': 'x1' }, question_id: 8 }))
  await ask(page, 'Ann Bee goals this season')
  await expect(sentence(page)).toHaveText(text)
  await expect(page.locator('.dock .chips button')).toHaveText([all])
  await page.getByRole('button', { name: all }).click()
  await expect(sentence(page)).toHaveText('Ann Bee has 11 goals in the last five seasons.')
  expect(sent[1]).toMatchObject({ question: all, earlier: [{ question: 'Ann Bee goals this season', headline: text }], follow_up_of: 8, known: { 'Ann Bee': 'x1' } })
})

test('a club without a match this season has a button for its last one, which gets an answer', async ({ page }) => {
  const last = 'What about 2025/26?'
  const text = "West Ham United haven't played in the competitions I cover this season."
  const say = 'Jarrod Bowen leads West Ham United with 9 goals in 2025/26.'
  const sent = await open(page, (body) => (body.question === last ? { ...goals, rewritten: 'West Ham United top scorer in 2025/26', card: { say } } : { message: text, card: { say: text, chips: [last] }, request: { query: 'top_players', team: 'West Ham United' }, names: { 'West Ham United': 't9' }, question_id: 8 }))
  await ask(page, 'West Ham United top scorer this season')
  await expect(sentence(page)).toHaveText(text)
  await expect(page.locator('.dock .chips button')).toHaveText([last])
  await page.getByRole('button', { name: last }).click()
  await expect(sentence(page)).toHaveText(say)
  expect(sent[1]).toMatchObject({ question: last, earlier: [{ question: 'West Ham United top scorer this season', headline: text }], follow_up_of: 8, known: { 'West Ham United': 't9' } })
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

test('picking who was meant sends the full question once, in the same tab', async ({ page }) => {
  const sent = await open(page, (body) => (body.question === 'bee goals' ? asked(bee) : goals))
  await ask(page, 'bee goals')
  await expect(sentence(page)).toHaveText('Who did you mean by “bee”?')
  await expect(page.locator('main .chips button')).toHaveText(['Zed Bee (Everton)', 'Al Bee (Chelsea)', 'None of these'])
  await page.getByRole('button', { name: 'Al Bee (Chelsea)' }).click()
  await expect(sentence(page)).toHaveText('Ann Bee has 3 goals this season.')
  await expect(page.locator('.question')).toHaveText('Al Bee goals')
  await expect(tabs(page)).toHaveCount(1)
  expect(sent).toHaveLength(2)
  expect(sent[1]).toMatchObject({ question: 'Al Bee goals', chosen: { 'Al Bee': 'x2' } })
})

test('a nickname typed without a pick is answered at once, and its club goes with the buttons and the next question', async ({ page }) => {
  const spurs = { ...goals, names: { 'Tottenham Hotspur': 't2' }, card: { say: 'Tottenham Hotspur won 3 of their last 5 games.', chips: ['Tottenham Hotspur top scorers'] } }
  const sent = await open(page, () => spurs)
  await ask(page, 'spurs last 5 games')
  await expect(sentence(page)).toHaveText('Tottenham Hotspur won 3 of their last 5 games.')
  await expect(page.getByText('Who did you mean')).toHaveCount(0)
  expect(sent).toEqual([{ question: 'spurs last 5 games', chosen: {} }])
  await page.getByRole('button', { name: 'Tottenham Hotspur top scorers' }).click()
  await expect.poll(() => sent.length).toBe(2)
  expect(sent[1]).toMatchObject({ chosen: { 'Tottenham Hotspur': 't2' }, known: { 'Tottenham Hotspur': 't2' } })
})

test('two names are asked about in turn, by keyboard, and sent together', async ({ page }) => {
  const sent = await open(page, (body) => (String(body.question).startsWith('bee') ? asked(bee, { ...arsenal, at: [[7, 14], [18, 25]] }) : goals))
  await page.getByRole('combobox').fill('bee vs gunners, 😀 gunners')
  await page.keyboard.press('Enter')
  await expect(sentence(page)).toBeFocused()
  await page.keyboard.press('Tab')
  await page.keyboard.press('Enter')
  await expect(sentence(page)).toHaveText('Who did you mean by “gunners”?')
  await expect(sentence(page)).toBeFocused()
  expect(sent).toHaveLength(1)
  await page.keyboard.press('Tab')
  await page.keyboard.press('Enter')
  await expect(sentence(page)).toHaveText('Ann Bee has 3 goals this season.')
  expect(sent[1]).toMatchObject({ question: 'Zed Bee vs Arsenal, 😀 Arsenal', chosen: { 'Zed Bee': 'x3', Arsenal: 't1' } })
})

test('"None of these" sends the question as it was typed', async ({ page }) => {
  const sent = await open(page, (body) => ('bee' in (body.chosen as object) ? goals : asked(bee)))
  await ask(page, 'bee goals')
  await page.getByRole('button', { name: 'None of these' }).click()
  await expect(sentence(page)).toHaveText('Ann Bee has 3 goals this season.')
  expect(sent[1]).toMatchObject({ question: 'bee goals', chosen: { bee: null } })
})

test('questions the app wrote are sent with the ids of the names in them', async ({ page }) => {
  const card = { ...goals.card, chips: ['Ann Bee last 5 games', 'And assists?'] }
  const sent = await open(page, () => ({ ...goals, card, names: { 'Ann Bee': 'x1', Arsenal: 't1' } }))
  await ask(page, 'top scorer')
  await page.getByRole('button', { name: 'Ann Bee last 5 games' }).click()
  await expect(sentence(page)).toBeVisible()
  await expect.poll(() => sent.length).toBe(2)
  expect(sent[1]).toMatchObject({ chosen: { 'Ann Bee': 'x1' }, known: { 'Ann Bee': 'x1', Arsenal: 't1' } })
  await ask(page, 'and Ann Bee?')
  await expect.poll(() => sent.length).toBe(3)
  expect(sent[2]).toMatchObject({ chosen: {}, known: { 'Ann Bee': 'x1' } })
})

test('the page shows how a follow-up was read, and nothing for a question that stood alone', async ({ page }) => {
  await open(page, (body) => (body.earlier ? { ...goals, rewritten: 'Ann Bee goals last season' } : goals))
  await ask(page, 'ann goals')
  await expect(sentence(page)).toBeVisible()
  await expect(page.getByText('Answering')).toHaveCount(0)
  await ask(page, 'last season?')
  await expect(page.getByText('Answering: Ann Bee goals last season')).toBeVisible()
})

test('a name asked about after the rewrite is put in the rewritten question', async ({ page }) => {
  const sent = await open(page, (body) => (body.earlier && !body.rewritten ? { ...asked(bee), rewritten: 'bee assists' } : { ...goals, ...(body.rewritten ? { rewritten: body.rewritten } : {}) }))
  await ask(page, 'top scorer')
  await expect(sentence(page)).toBeVisible()
  await ask(page, 'his assists?')
  await page.getByRole('button', { name: 'Zed Bee (Everton)' }).click()
  await expect(page.getByText('Answering: Zed Bee assists')).toBeVisible()
  await expect(page.locator('.question')).toHaveText('his assists?')
  expect(sent[2]).toMatchObject({ question: 'his assists?', rewritten: 'Zed Bee assists', chosen: { 'Zed Bee': 'x3' } })
})

test('Tab picks the highlighted Suggestion without sending, and the next Tab moves to the Ask button', async ({ page }) => {
  const sent = await open(page)
  const box = page.getByRole('combobox')
  await box.pressSequentially('goals cole')
  await page.keyboard.press('ArrowDown')
  await page.keyboard.press('Tab')
  await expect(box).toHaveValue('goals Ashley Cole ')
  await expect(box).toBeFocused()
  expect(await box.evaluate((input: HTMLInputElement) => input.selectionStart)).toBe('goals Ashley Cole '.length)
  await expect(page.getByRole('option')).toHaveCount(0)
  await page.keyboard.press('Tab')
  await expect(page.getByRole('button', { name: 'Ask', exact: true })).toBeFocused()
  expect(sent).toEqual([])
  await page.keyboard.press('Enter')
  await expect(sentence(page)).toBeVisible()
  expect(sent[0]).toMatchObject({ question: 'goals Ashley Cole' })
  expect(Object.keys(sent[0].chosen as object)).toEqual(['Ashley Cole'])
})

test('Shift+Tab moves back and never picks, with the Suggestions open or closed', async ({ page }) => {
  const sent = await open(page)
  const box = page.getByRole('combobox')
  await box.pressSequentially('cole')
  await expect(page.getByRole('option')).toHaveCount(5)
  for (const _ of ['open', 'closed']) {
    await page.keyboard.press('Shift+Tab')
    await expect(box).not.toBeFocused()
    await expect(page.getByRole('button', { name: 'Ask', exact: true })).not.toBeFocused()
    await expect(box).toHaveValue('cole')
    await expect(page.getByRole('option')).toHaveCount(0)
    await page.keyboard.press('Tab')
    await expect(box).toBeFocused()
  }
  expect(sent).toEqual([])
})

test('Backspace right after a pick with Tab puts the typed words back', async ({ page }) => {
  await open(page)
  const box = page.getByRole('combobox')
  await box.pressSequentially('goals cole')
  await page.keyboard.press('Tab')
  await expect(box).toHaveValue('goals Cole Palmer ')
  await page.keyboard.press('Backspace')
  await expect(box).toHaveValue('goals cole')
})
