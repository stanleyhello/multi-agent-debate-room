/*
File Name:   debate-archive.spec.js
AI Use Citation:
Assistance Tool:  Claude Code
Scope of Help:  Add format to mocked rows and the format label / tab filter test
Transcript:  docs/genai_prompts/ne-collaborationroom-saving.md
*/
import { test, expect } from '@playwright/test';

const debate = (id, extra = {}) => ({ run_id: id, question_text: `Archived question ${id}`,
  status: 'completed', started_at: '2026-11-05T12:00:00Z', round_count: 2, source: 'app', format: 'debate_room',
  participants: [{ label: 'Agent A', model: 'gpt-6-luna', provider: 'openai', assigned_side: 'for' },
    { label: 'Agent B', model: 'claude-haiku-5-5', provider: 'anthropic', assigned_side: 'against' }],
  winner: 'Agent A', ...extra });

test('archive loads real rows through navigation, refresh and legacy direct links', async ({ page }) => {
  await page.route('**/debates?*', route => route.fulfill({ json: [debate(7)] }));
  await page.goto('/');
  await page.evaluate(() => { window.spaNavigationMarker = 'preserved'; });
  await page.getByRole('navigation', { name: 'Main navigation' }).getByRole('link', { name: 'Archive', exact: true }).click();
  expect(await page.evaluate(() => window.spaNavigationMarker)).toBe('preserved');
  for (const refresh of [false, true]) {
    if (refresh) await page.reload();
    await expect(page.getByRole('heading', { name: 'Past Debates' })).toBeVisible();
    await expect(page.locator('.archive-row')).toHaveCount(1);
    await expect(page.locator('.archive-row')).toContainText('Archived question 7');
    await expect(page.locator('.archive-winner')).toContainText('Agent A');
    await expect(page.locator('.archive-row time')).toHaveAttribute('datetime', '2026-11-05T12:00:00Z');
  }
  await page.goto('/es/debate-archive?view=list#archive-section-title');
  await expect(page).toHaveURL(/\/debate-archive\?view=list#archive-section-title$/);
  await expect(page.locator('.archive-row')).toHaveCount(1);
  await page.locator('.archive-row').click();
  await expect(page).toHaveURL(/\/debate-archive\/7$/);
  await expect(page.getByRole('link', { name: /Back to archive/ })).toBeVisible();
  await page.reload();
  await page.getByRole('link', { name: 'Back to archive' }).click();
  await expect(page.locator('.archive-row')).toHaveCount(1);
});

test('archive shows empty state and recovers from an initial failure', async ({ page }) => {
  let fail = true;
  await page.route('**/debates?*', route => route.fulfill(fail ? { status: 503, json: { detail: 'unavailable' } } : { json: [] }));
  await page.goto('/debate-archive');
  await expect(page.getByRole('alert')).toHaveText('Could not load debates.');
  fail = false;
  await page.getByRole('button', { name: 'Retry' }).click();
  await expect(page.getByText('No debates yet')).toBeVisible();
  await expect(page.getByRole('alert')).toHaveCount(0);
});

test('archive pagination retries failed pages without losing or duplicating earlier rows', async ({ page }) => {
  let failPage = true;
  await page.route('**/debates?*', route => {
    const url = new URL(route.request().url());
    expect(url.searchParams.get('limit')).toBe('20');
    if (url.searchParams.get('offset') === '0') return route.fulfill({ json: Array.from({ length: 20 }, (_, i) => debate(i + 1)) });
    expect(url.searchParams.get('offset')).toBe('20');
    return route.fulfill(failPage ? { status: 503, json: {} } : { json: [debate(21, { status: 'failed', winner: null })] });
  });
  await page.goto('/debate-archive');
  await expect(page.locator('.archive-row')).toHaveCount(20);
  await page.getByRole('button', { name: 'Load more' }).click();
  await expect(page.getByRole('alert')).toBeVisible();
  await expect(page.locator('.archive-row')).toHaveCount(20);
  failPage = false;
  await page.getByRole('button', { name: 'Retry' }).click();
  await expect(page.locator('.archive-row')).toHaveCount(21);
  await expect(page.locator('.archive-row').last()).toContainText('Failed');
  await expect(page.locator('.archive-row').last()).toContainText('No verdict');
  await expect(page.getByRole('button', { name: 'Load more' })).toHaveCount(0);
});

test('loaded archive rows and navigation fit desktop and narrow mobile screens', async ({ page }) => {
  await page.route('**/debates?*', route => route.fulfill({ json: [debate(1, { question_text: 'A long archived question '.repeat(12) })] }));
  for (const width of [1280, 390, 320]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto('/debate-archive');
    await expect(page.locator('.archive-row')).toHaveCount(1);
    await expect(page.getByRole('heading', { level: 1 })).toHaveCSS('text-align', 'center');
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    const box = await page.locator('.archive-row').boundingBox();
    expect(box.x).toBeGreaterThanOrEqual(0);
    expect(box.x + box.width).toBeLessThanOrEqual(width);
    if (width < 992) await page.getByRole('button', { name: 'Toggle navigation' }).click();
    await expect(page.getByRole('navigation', { name: 'Main navigation' }).getByRole('link', { name: 'Archive', exact: true })).toBeVisible();
  }
});

test('archive shows format labels and tabs filter by format', async ({ page }) => {
  const requests = [];
  await page.route('**/debates?*', route => {
    const format = new URL(route.request().url()).searchParams.get('format');
    requests.push(format);
    route.fulfill({ json: [debate(format ? 2 : 1, { format: format ?? 'debate_room' })] });
  });
  await page.goto('/debate-archive');
  await expect(page.locator('.archive-row .page-badge').first()).toHaveText('Debate Room');
  await page.getByRole('tab', { name: 'Collaboration Room' }).click();
  await expect(page.locator('.archive-row .page-badge').first()).toHaveText('Collaboration Room');
  expect(requests).toEqual([null, 'collaboration_room']);
});

test('retry after a failed tab switch reloads the first page of the new tab', async ({ page }) => {
  let failTab = true;
  const requests = [];
  await page.route('**/debates?*', route => {
    const params = new URL(route.request().url()).searchParams;
    const format = params.get('format');
    requests.push({ format, offset: params.get('offset') });
    if (!format) return route.fulfill({ json: Array.from({ length: 20 }, (_, i) => debate(i + 1)) });
    return route.fulfill(failTab ? { status: 503, json: {} } : { json: [debate(100, { format })] });
  });
  await page.goto('/debate-archive');
  await expect(page.locator('.archive-row')).toHaveCount(20);
  await page.getByRole('tab', { name: 'Collaboration Room' }).click();
  await expect(page.getByRole('alert')).toBeVisible();
  failTab = false;
  await page.getByRole('button', { name: 'Retry' }).click();
  await expect(page.locator('.archive-row')).toHaveCount(1);
  await expect(page.locator('.archive-row .page-badge').first()).toHaveText('Collaboration Room');
  expect(requests.at(-1)).toEqual({ format: 'collaboration_room', offset: '0' });
});
