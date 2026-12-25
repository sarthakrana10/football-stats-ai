import { expect, test, type Page } from '@playwright/test'

async function openQuestion(page: Page, assumptions: string[], more = {}) {
  const row = { id: 7, asked_at: '2026-12-23T00:00:00Z', question: 'Best finisher?', answer_status: 'answered', answer_type: 'computed', verdict: null, flagged: false, cost_usd: 0.001 }
  await page.addInitScript(() => sessionStorage.setItem('admin_token', 'made-up'))
  await page.route('**/api/admin/questions?*', (route) => route.fulfill({ json: [row] }))
  await page.route('**/api/admin/questions/7', (route) => route.fulfill({
    json: { ...row, failed_step: null, verdict_note: null, trace: { calls: [], request: null, rewritten: 'Best finisher in La Liga?', error: null, answer: { headline: 'Ann Bee: 0.3', read_as: 'from player_seasons_ai', assumptions }, ...more } },
  }))
  await page.goto('/admin')
  await page.getByRole('button', { name: 'Best finisher?' }).click()
  await expect(page.getByText('Read as: from player_seasons_ai')).toBeVisible()
  await expect(page.getByText('Rewritten as: Best finisher in La Liga?')).toBeVisible()
}

test('a question’s page lists every Assumption label', async ({ page }) => {
  await openQuestion(page, ['Season: 2026/27', 'Best finisher = goals per shot', 'All competitions'])
  await expect(page.getByText('Assumed: Season: 2026/27, Best finisher = goals per shot, All competitions')).toBeVisible()
})

test('a question with no Assumption labels has no such line', async ({ page }) => {
  await openQuestion(page, [])
  await expect(page.getByText('Assumed:')).toHaveCount(0)
})

test('a question’s page says how it was read and where the time went', async ({ page }) => {
  await openQuestion(page, [], {
    read_by: 'code',
    times: { connections: [{ to: 'main', ms: 812 }, { to: 'AI', ms: 95 }], names_ms: 430, queries: [{ sql: 'select max(season) from matches', ms: 61 }] },
  })
  await expect(page.getByText('Read by: code')).toBeVisible()
  const times = page.getByRole('region', { name: 'Times' }).getByRole('row')
  await expect(times).toHaveText(['PartTime', 'Connecting (main)812 ms', 'Connecting (AI)95 ms', 'Finding names, with their queries430 ms', 'select max(season) from matches61 ms'])
})

test('a question logged before the times were still opens', async ({ page }) => {
  await openQuestion(page, [])
  await expect(page.getByText('Read by:')).toHaveCount(0)
  await expect(page.getByRole('region', { name: 'Times' })).toHaveCount(0)
})
