import { expect, test, type Page } from '@playwright/test'
import { open, sentence } from './helpers.ts'

const box = (page: Page) => page.getByRole('combobox')
const options = (page: Page) => page.getByRole('option')
const names = (page: Page) => options(page).locator('b')
const highlighted = (page: Page) => page.locator('[role=option][aria-selected=true] b')
const type = (page: Page, text: string) => box(page).pressSequentially(text)
const press = (page: Page, key: string) => page.keyboard.press(key)
const cursor = (page: Page) => box(page).evaluate((input: HTMLInputElement) => input.selectionStart)

test('suggestions start at 3 letters and show at most 5, in the order the server sends', async ({ page }) => {
  await open(page)
  await type(page, 'co')
  await expect(options(page)).toHaveCount(0)
  await type(page, 'l')
  await expect(names(page)).toHaveText(['Cole Palmer', 'Ashley Cole', 'Andy Cole', 'Cole Un', 'Cole Deux'])
  await expect(options(page).first()).toContainText('Chelsea')
})

test('suggestions ignore accents and know short names', async ({ page }) => {
  await open(page)
  await type(page, 'hojl')
  await expect(names(page)).toHaveText(['Rasmus Højlund'])
  await box(page).fill('spurs')
  await expect(names(page)).toHaveText(['Tottenham Hotspur'])
  await box(page).fill('gross')
  await expect(names(page)).toHaveText(['Pascal Groß'])
})

test('another letter does not strip the accents from every name again', async ({ page }) => {
  await page.addInitScript(() => {
    const normalize = String.prototype.normalize
    Object.assign(window, { folds: 0 })
    String.prototype.normalize = function (form) { (window as unknown as { folds: number }).folds++; return normalize.call(this, form) }
  })
  const folds = () => page.evaluate(() => (window as unknown as { folds: number }).folds)
  await open(page)
  await type(page, 'col')
  await expect(options(page)).toHaveCount(5)
  const before = await folds()
  await type(page, 'e')
  await expect(box(page)).toHaveValue('cole')
  // One for the typed word, not one for each of the 14 names.
  expect(await folds() - before).toBeLessThan(5)
})

test('question words bring up nobody, but names that are also ordinary words do', async ({ page }) => {
  await open(page)
  await type(page, 'who scored')
  await expect(options(page)).toHaveCount(0)
  await box(page).fill('young')
  await expect(names(page)).toHaveText(['Ashley Young'])
})

test('a tapped name goes into the question, is sent with its id and is kept for follow-ups', async ({ page }) => {
  const sent = await open(page)
  await type(page, 'how many goals has pal')
  await options(page).first().click()
  await expect(box(page)).toHaveValue('how many goals has Cole Palmer ')
  await expect(box(page)).toBeFocused()
  expect(await cursor(page)).toBe('how many goals has Cole Palmer '.length)
  await expect(options(page)).toHaveCount(0)
  await expect(page.locator('main .chips button')).toHaveCount(0)
  expect(sent).toEqual([])
  await type(page, 'got')
  await page.getByRole('button', { name: 'Ask', exact: true }).click()
  await expect(sentence(page)).toBeVisible()
  expect(sent[0]).toMatchObject({ question: 'how many goals has Cole Palmer got', chosen: { 'Cole Palmer': 'p1' } })
  await page.getByRole('button', { name: 'And assists?' }).click()
  await expect.poll(() => sent.length).toBe(2)
  expect(sent[1]).toMatchObject({ chosen: {}, known: { 'Cole Palmer': 'p1' } })
})

test('a name picked in the middle of a question leaves the cursor right after it', async ({ page }) => {
  await open(page)
  await type(page, 'has  scored')
  for (let i = 0; i < ' scored'.length; i++) await press(page, 'ArrowLeft')
  await type(page, 'pal')
  await press(page, 'Enter')
  await expect(box(page)).toHaveValue('has Cole Palmer scored')
  expect(await cursor(page)).toBe('has Cole Palmer '.length)
})

test('asking still works when the names cannot load', async ({ page }) => {
  const sent = await open(page, undefined, { names: 'error' })
  await type(page, 'cole goals')
  await expect(options(page)).toHaveCount(0)
  await press(page, 'Enter')
  await expect(sentence(page)).toBeVisible()
  expect(sent[0]).toMatchObject({ question: 'cole goals', chosen: {} })
})

test('Enter picks the highlighted name and only the next Enter sends', async ({ page }) => {
  const sent = await open(page)
  await type(page, 'cole')
  await press(page, 'Enter')
  await expect(box(page)).toHaveValue('Cole Palmer ')
  expect(await cursor(page)).toBe('Cole Palmer '.length)
  expect(sent).toEqual([])
  await press(page, 'Enter')
  await expect(sentence(page)).toBeVisible()
  expect(sent).toHaveLength(1)
  expect(sent[0]).toMatchObject({ question: 'Cole Palmer' })
})

test('holding Enter counts once', async ({ page }) => {
  const sent = await open(page)
  await type(page, 'cole')
  for (let i = 0; i < 5; i++) await page.keyboard.down('Enter')
  await page.keyboard.up('Enter')
  await expect(box(page)).toHaveValue('Cole Palmer ')
  await page.waitForTimeout(100)
  expect(sent).toEqual([])
})

test('the arrow keys move the highlight, around both ends', async ({ page }) => {
  await open(page)
  await type(page, 'cole')
  await expect(highlighted(page)).toHaveText('Cole Palmer')
  await press(page, 'ArrowDown')
  await expect(highlighted(page)).toHaveText('Ashley Cole')
  await press(page, 'ArrowUp')
  await press(page, 'ArrowUp')
  await expect(highlighted(page)).toHaveText('Cole Deux')
  await press(page, 'ArrowDown')
  await expect(highlighted(page)).toHaveText('Cole Palmer')
  await press(page, 'ArrowDown')
  await press(page, 'Enter')
  await expect(box(page)).toHaveValue('Ashley Cole ')
})

test('Space closes the list and keeps the words; the next letter brings it back', async ({ page }) => {
  const sent = await open(page)
  await type(page, 'cole ')
  await expect(options(page)).toHaveCount(0)
  await expect(box(page)).toHaveValue('cole ')
  await type(page, 'p')
  await expect(names(page)).toHaveText(['Cole Palmer'])
  await press(page, 'Backspace')
  await press(page, 'Enter')
  await expect(sentence(page)).toBeVisible()
  expect(sent[0]).toMatchObject({ question: 'cole', chosen: {} })
})

test('a pick replaces exactly the typed words, even with extra spaces between them', async ({ page }) => {
  await open(page)
  await type(page, 'goals cole  p')
  await press(page, 'Enter')
  await expect(box(page)).toHaveValue('goals Cole Palmer ')
})

test('Escape closes the list and keeps the words, so Enter then sends them', async ({ page }) => {
  const sent = await open(page)
  await type(page, 'cole')
  await press(page, 'Escape')
  await expect(options(page)).toHaveCount(0)
  await expect(box(page)).toHaveValue('cole')
  expect(sent).toEqual([])
  await press(page, 'Enter')
  await expect(sentence(page)).toBeVisible()
  expect(sent[0]).toMatchObject({ question: 'cole', chosen: {} })
})

test('tapping elsewhere closes the list and keeps the words', async ({ page }) => {
  const sent = await open(page)
  await type(page, 'cole')
  await page.getByRole('heading', { level: 1 }).click()
  await expect(options(page)).toHaveCount(0)
  await expect(box(page)).toHaveValue('cole')
  expect(sent).toEqual([])
})

test('the Ask button sends exactly what is typed, even with the list open', async ({ page }) => {
  const sent = await open(page)
  await type(page, 'cole')
  await expect(options(page)).toHaveCount(5)
  await page.getByRole('button', { name: 'Ask', exact: true }).click()
  await expect(sentence(page)).toBeVisible()
  expect(sent[0]).toMatchObject({ question: 'cole', chosen: {} })
})

test('Backspace right after a pick puts the typed words back and forgets the pick', async ({ page }) => {
  const sent = await open(page)
  await type(page, 'goals cole')
  await press(page, 'Enter')
  await press(page, 'Backspace')
  await expect(box(page)).toHaveValue('goals cole')
  expect(await cursor(page)).toBe('goals cole'.length)
  await expect(options(page)).toHaveCount(0)
  await press(page, 'Backspace')
  await expect(box(page)).toHaveValue('goals col')
  await expect(options(page)).toHaveCount(0)
  await type(page, 'e')
  await expect(options(page)).toHaveCount(5)
  await press(page, 'Escape')
  await press(page, 'Enter')
  await expect(sentence(page)).toBeVisible()
  expect(sent[0]).toMatchObject({ question: 'goals cole', chosen: {} })
})

test('Backspace undoes a tapped name in the middle of a question', async ({ page }) => {
  await open(page)
  await type(page, 'has  scored')
  for (let i = 0; i < ' scored'.length; i++) await press(page, 'ArrowLeft')
  await type(page, 'pal')
  await options(page).first().click()
  await press(page, 'Backspace')
  await expect(box(page)).toHaveValue('has pal scored')
  expect(await cursor(page)).toBe('has pal'.length)
})

test('after any other key, Backspace deletes one letter', async ({ page }) => {
  await open(page)
  await type(page, 'cole')
  await press(page, 'Enter')
  await type(page, 'g')
  await press(page, 'Backspace')
  await expect(box(page)).toHaveValue('Cole Palmer ')
  await box(page).fill('')
  await type(page, 'cole')
  await press(page, 'Enter')
  await press(page, 'ArrowLeft')
  await press(page, 'Backspace')
  await expect(box(page)).toHaveValue('Cole Palme ')
})

test('dashes on their own bring up nobody', async ({ page }) => {
  await open(page)
  await type(page, 'goals ---')
  await expect(options(page)).toHaveCount(0)
})

test('a name that would make the question too long is not put in', async ({ page }) => {
  await open(page)
  const long = `${'x'.repeat(290)} pal`
  await box(page).fill(long)
  await press(page, 'Enter')
  await expect(box(page)).toHaveValue(long)
  await expect(options(page)).toHaveCount(0)
})

test('editing a picked name drops the pick, even if it is typed back', async ({ page }) => {
  const sent = await open(page)
  const box = page.getByRole('combobox')
  await box.pressSequentially('ann b')
  await page.keyboard.press('Enter')
  await expect(box).toHaveValue('Ann Bee ')
  await page.keyboard.press('ArrowLeft')
  await page.keyboard.press('Backspace')
  await page.keyboard.press('Escape')
  await page.keyboard.type('e')
  await page.keyboard.press('Escape')
  await expect(box).toHaveValue('Ann Bee ')
  await page.getByRole('button', { name: 'Ask', exact: true }).click()
  expect(sent[0]).toMatchObject({ question: 'Ann Bee', chosen: {} })
})

test('a club typed by its nickname is suggested before players with a name like it', async ({ page }) => {
  await open(page, undefined, { names: [['p1', 'Romano Schmid', 'Werder Bremen'], ['t1', 'AS Roma', null, ['roma']]] })
  await page.getByRole('combobox').pressSequentially('roma')
  await expect(page.getByRole('option').first()).toContainText('AS Roma')
})
