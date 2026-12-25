import { expect, test, type Page } from '@playwright/test'

/** The paths the page has asked for, with the made-up examples as the server's reply. */
async function requests(page: Page) {
  const paths: string[] = []
  page.on('request', (request) => paths.push(new URL(request.url()).pathname))
  await page.route('**/api/**', (route) => route.fulfill({ json: [] }))
  await page.route('**/api/examples', (route) => route.fulfill({ json: [{ question: 'An example', answer: { message: 'Hello' } }] }))
  return paths
}

const early = [/^\/assets\/App-.*\.js$/, /^\/assets\/App-.*\.css$/, /^\/api\/examples$/]
const count = (paths: string[], path: RegExp) => paths.filter((entry) => path.test(entry)).length

test('the page and its Examples start loading before the first script has arrived, and only once', async ({ page }) => {
  const paths = await requests(page)
  let arrive = () => {}
  const held = new Promise<void>((resolve) => (arrive = resolve))
  await page.route('**/assets/index-*.js', async (route) => {
    await held
    await route.continue()
  })
  await page.goto('/', { waitUntil: 'commit' })
  for (const path of early) await expect.poll(() => count(paths, path)).toBe(1)
  arrive()
  await expect(page.getByRole('button', { name: 'An example' })).toBeVisible()
  await page.waitForLoadState('networkidle')
  expect(early.map((path) => count(paths, path))).toEqual([1, 1, 1])
})

test('the admin page loads nothing of the main page', async ({ page }) => {
  const paths = await requests(page)
  await page.goto('/admin')
  await expect(page.getByRole('heading').first()).toBeVisible()
  await page.waitForLoadState('networkidle')
  expect(early.map((path) => count(paths, path))).toEqual([0, 0, 0])
})
