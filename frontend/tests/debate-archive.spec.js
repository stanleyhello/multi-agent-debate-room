/*
File Name:   debate-archive.spec.js
AI Use Citation:
Assistance Tool:  Claude Code
Scope of Help:  Add format to mocked rows and the format label / tab filter test
Transcript:  docs/genai_prompts/ne-collaborationroom-saving.md
*/
import { test, expect } from '@playwright/test';

test.beforeEach(async ({ page }) => {
  await page.route('**/evaluations', route => route.fulfill({ json: [] }));
  await page.route('**/forecasting', route => route.fulfill({ json: { runs: [] } }));
});

const debate = (id, extra = {}) => ({ run_id: id, question_text: `Archived question ${id}`,
  status: 'completed', started_at: '2026-11-05T12:00:00Z', round_count: 2, source: 'app', format: 'debate_room',
  participants: [{ label: 'Agent A', model: 'gpt-6-luna', provider: 'openai', assigned_side: 'for' },
    { label: 'Agent B', model: 'claude-haiku-5-5', provider: 'anthropic', assigned_side: 'against' }],
  winner: 'Agent A', ...extra });

test('archive loads real rows through navigation, refresh and legacy direct links', async ({ page }) => {
  await page.route('**/debates?*', route => route.fulfill({ json: [debate(7)] }));
  await page.route('**/debates/7', route => route.fulfill({ json: { ...debate(7), messages: [], judgment: null } }));
  await page.goto('/');
  await page.evaluate(() => { window.spaNavigationMarker = 'preserved'; });
  await page.getByRole('navigation', { name: 'Main navigation' }).getByRole('link', { name: 'Archive', exact: true }).click();
  expect(await page.evaluate(() => window.spaNavigationMarker)).toBe('preserved');
  for (const refresh of [false, true]) {
    if (refresh) await page.reload();
    await expect(page.getByRole('heading', { name: 'Saved runs' })).toBeVisible();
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
  await expect(page.locator('.archive-detail header h1')).toHaveText('Archived question 7');
  await expect(page.locator('.archive-detail .archive-participants')).toContainText('Agent A');
  await expect(page.locator('.archive-detail .archive-transcript-head h2')).toHaveText('Transcript');
  await page.reload();
  await page.getByRole('link', { name: 'Back to archive' }).click();
  await expect(page.locator('.archive-row')).toHaveCount(1);
});

test('archive shows empty state and recovers from an initial failure', async ({ page }) => {
  let fail = true;
  await page.route('**/debates?*', route => route.fulfill(fail ? { status: 503, json: { detail: 'unavailable' } } : { json: [] }));
  await page.goto('/debate-archive');
  await expect(page.getByRole('alert')).toHaveText('Could not load rooms.');
  fail = false;
  await page.getByRole('button', { name: 'Retry' }).click();
  await expect(page.getByText('No saved runs yet')).toBeVisible();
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

const mmluRun = {
  id: 'b'.repeat(32), created_at: '2026-11-08T12:00:00Z', status: 'completed', mode: 'voting',
  configuration: { model: 'openrouter/qwen/qwen3.7-flash', agent_count: 5, subjects: [],
    seed: 42, max_tokens: 16384, temperature: 0, output_format: 'structured' },
  summary: { total: 500, answered: 480, errors: 20, correct: 432, accuracy: 0.9, sample_accuracy: 0.864,
    invalid: 0, total_tokens: 500, latency_ms: 1000, subjects: {} },
  results: [{ question_id: 14, category: 'math', question: 'Saved MMLU question', options: ['One', 'Two'],
    status: 'answered', correct: true, answer: 'A', selected_option: 'A',
    votes: [{ agent_index: 1, selected_option: 'A', status: 'answered', response: 'Saved vote explanation.' }] }],
};

const forecastRun = {
  id: 'c'.repeat(32), created_at: '2026-11-06T12:00:00Z', status: 'completed', dataset: 'futuresearch-ai/BTF-3',
  question_count: 20, configuration: { model: 'openrouter/openai/gpt-oss-120b', engine: 'average',
    agent_count: 3, reasoning_effort: 'medium', max_tokens: 30000 },
  provider_routing: { order: ['groq'] },
  summary: { mean_brier_completed: 0.23205, completion_rate: 0.9, invalid_count: 2, model_call_attempts: 60, known_cost_usd: 0.5 },
  results: [{ item_id: 'q1', question: 'Saved forecasting question', status: 'answered', outcome: 0,
    probability: 0.4, brier: 0.16, resolution_criteria: 'The event has to occur by the deadline.',
    explanation: ['Saved reasoning.'] }], attempts: [],
};

async function mockEvaluationRuns(page) {
  const pending = { ...mmluRun, id: 'd'.repeat(32), status: 'paused', created_at: '2026-11-04T12:00:00Z',
    summary: { ...mmluRun.summary, answered: 126, errors: 1 } };
  await page.route('**/evaluations**', route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith('/dataset')) return route.fulfill({ json: { ready: false } });
    if (path === '/evaluations') return route.fulfill({ json: [pending, mmluRun] });
    if (path.endsWith('/sample')) return route.fulfill({ json: { questions: [
      { question_id: 14, category: 'math', question: 'Saved MMLU question', options: ['One', 'Two'] },
      ...Array.from({ length: 499 }, (_, i) => ({
        question_id: i + 15, question: `Pending question ${i + 15}`, category: 'math', options: ['A pending option', 'Another pending option'],
      })),
    ] } });
    const saved = [mmluRun, pending].find(run => path === `/evaluations/${run.id}`);
    expect(saved).toBeTruthy();
    return route.fulfill({ json: saved });
  });
  await page.route(/\/forecasting(?:\/|$)/, route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith('/dataset')) return route.fulfill({ json: { ready: false } });
    if (path === '/forecasting') return route.fulfill({
      json: { runs: [forecastRun, { ...forecastRun, dataset: 'demo', id: 'a'.repeat(32) }] },
    });
    expect(path).toBe(`/forecasting/runs/${forecastRun.id}`);
    return route.fulfill({ json: forecastRun });
  });
}

test('all Archive formats place their badges at the same top-right inset', async ({ page }) => {
  await mockEvaluationRuns(page);
  await page.route('**/debates?*', route => route.fulfill({ json: [
    debate(1),
    debate(2, { format: 'collaboration_room', question_text: 'A long archived discussion '.repeat(8) }),
  ] }));
  await page.goto('/debate-archive');
  const rows = page.locator('.archive-row');
  await expect(rows).toHaveCount(5);

  for (const width of [1280, 320]) {
    await page.setViewportSize({ width, height: 900 });
    const positions = await rows.evaluateAll(cards => cards.map(card => {
      const bounds = card.getBoundingClientRect();
      const badge = card.querySelector('.archive-format').getBoundingClientRect();
      return { top: Math.round(badge.top - bounds.top), right: Math.round(bounds.right - badge.right) };
    }));
    expect(positions).toEqual(Array.from({ length: 5 }, () => positions[0]));
    expect(positions[0]).toEqual({ top: 11, right: 13 });
  }
});

test('mixed archive paginates by date and shows sample accuracy, forecast coverage, and incomplete progress', async ({ page }) => {
  await mockEvaluationRuns(page);
  const rooms = Array.from({ length: 21 }, (_, i) => debate(21 - i, {
    started_at: `2026-11-${String(26 - i).padStart(2, '0')}T10:00:00Z`,
  }));
  const offsets = [];
  await page.route('**/debates?*', route => {
    const offset = Number(new URL(route.request().url()).searchParams.get('offset'));
    offsets.push(offset);
    return route.fulfill({ json: rooms.slice(offset, offset + 20) });
  });
  await page.goto('/debate-archive');
  const rows = page.locator('.archive-row');
  await expect(rows).toHaveCount(20);
  await expect(rows.nth(18)).toContainText('86.4%');
  await expect(rows.nth(18)).toContainText('432 of 500 correct');
  await expect(rows.nth(18)).toContainText('Qwen3.7 Flash');
  await expect(rows.last()).toContainText('Archived question 3');
  await page.getByRole('button', { name: 'Load more' }).click();
  await expect(rows).toHaveCount(24);
  await expect(rows.nth(21)).toContainText('18 of 20 scored');
  await expect(rows.nth(21)).toContainText('0.2321');
  await expect(rows.last()).toContainText('127 of 500 processed');
  await expect(rows.last()).not.toContainText('Sample accuracy');
  expect(offsets).toEqual([0, 20]);
});

test('MMLU opens a reloadable Archive detail page with votes and the full sample', async ({ page }) => {
  await mockEvaluationRuns(page);
  await page.goto('/debate-archive?tab=mmlu');
  const cards = page.locator('a.archive-evaluation');
  await expect(cards).toHaveCount(2);
  await cards.first().click();
  await expect(page).toHaveURL(new RegExp(`/debate-archive/mmlu/${mmluRun.id}$`));
  await expect(page.locator('.archive-detail header h1')).toHaveText('Voting · 5 agents');
  const badge = page.locator('.archive-detail-bar .archive-format');
  await expect(badge).toHaveText('MMLU-Pro');
  await expect(badge).toHaveCSS('background-image', /linear-gradient/);
  await expect(page.locator('.archive-detail .archive-participants')).toContainText('openrouter/qwen/qwen3.7-flash');
  await expect(page.locator('.archive-detail .archive-stats').first()).toContainText('86.4%');
  const settingCards = page.getByRole('region', { name: 'Run settings' }).locator('.archive-stats article');
  await expect(settingCards).toHaveText(['Sample seed42', 'Max output tokens16,384', 'Temperature0', 'Answer formatstructured']);
  await page.getByText('More run settings', { exact: true }).click();
  await expect(page.getByText(mmluRun.id, { exact: true })).toBeVisible();
  await expect(page.locator('.archive-detail .archive-transcript-head h2').last()).toHaveText('Questions (500)');
  await expect(page.getByRole('heading', { name: 'Questions (500)' })).toBeVisible();
  await expect(page.getByText('1–25 of 500')).toBeVisible();
  await page.getByText('Saved MMLU question').click();
  await expect(page.getByText('Saved vote explanation.')).toBeVisible();
  await page.getByRole('button', { name: 'Next', exact: true }).click();
  await expect(page.getByText('26–50 of 500')).toBeVisible();
  await expect(page.getByText('Pending question 39', { exact: true })).toBeVisible();
  await page.getByLabel('Question status').selectOption('correct');
  await expect(page.locator('.archive-batch-question')).toHaveCount(1);
  await expect(page.getByText('Saved MMLU question')).toBeVisible();
  await expect(page.getByRole('link', { name: 'Download JSON' })).toHaveAttribute('href', new RegExp(`/evaluations/${mmluRun.id}/export$`));

  await page.reload();
  await expect(page.getByRole('heading', { name: 'Questions (500)' })).toBeVisible();
  await page.getByRole('link', { name: 'Back to archive' }).click();
  await expect(page.getByRole('tab', { name: 'MMLU-Pro' })).toHaveAttribute('aria-selected', 'true');
  await cards.last().click();
  await expect(page).toHaveURL(/\/debate-archive\/mmlu\/d{32}$/);
  await expect(page.getByRole('heading', { name: 'Questions (500)' })).toBeVisible();
  await page.getByLabel('Question status').selectOption('pending');
  await page.getByText('Pending question 15', { exact: true }).click();
  await expect(page.locator('.archive-batch-question[open]').getByText('A pending option', { exact: true })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Open in Evaluation' })).toHaveAttribute('href', /mmlu-evaluation\?run=d{32}#saved-run$/);
  for (const width of [1280, 390, 320]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  }
  await page.getByRole('link', { name: 'Back to archive' }).click();
  await expect(cards).toHaveCount(2);
});

test('Forecasting opens an Archive detail page from All and links to the same evaluation', async ({ page }) => {
  await page.route('**/debates?*', route => route.fulfill({ json: [] }));
  await mockEvaluationRuns(page);
  await page.goto('/debate-archive');
  const card = page.getByRole('link', { name: /Average.*Forecasting/ });
  await card.click();
  await expect(page).toHaveURL(new RegExp(`/debate-archive/forecasting/${forecastRun.id}$`));
  await expect(page.locator('.archive-detail header h1')).toHaveText('Average · 3 agents');
  const badge = page.locator('.archive-detail-bar .archive-format');
  await expect(badge).toHaveText('Forecasting');
  await expect(badge).toHaveCSS('background-image', /linear-gradient/);
  const settingCards = page.getByRole('region', { name: 'Run settings' }).locator('.archive-stats article');
  await expect(settingCards).toHaveText(['Reasoning effortmedium', 'Max output tokens30,000', 'Providersgroq']);
  await expect(page.getByRole('link', { name: 'Back to archive' })).toHaveAttribute('href', '/debate-archive');
  await expect(page.getByText('$0.5000', { exact: true })).toBeVisible();
  await expect(page.getByText('40.0%', { exact: true })).toBeVisible();
  await page.getByText('Saved forecasting question').click();
  await expect(page.getByText('The event has to occur by the deadline.')).toBeVisible();
  await expect(page.getByText('Saved reasoning.')).toBeVisible();
  await page.getByRole('link', { name: 'Open in Evaluation' }).click();
  await expect(page).toHaveURL(new RegExp(`/forecasting-evaluation\\?run=${forecastRun.id}#saved-run$`));
  await expect(page.getByRole('combobox', { name: 'Saved runs' })).toHaveValue(forecastRun.id);
  await expect(page.getByRole('cell', { name: '40.0%', exact: true })).toBeVisible();
});

test('a failed batch detail fetch can be retried on its Archive page', async ({ page }) => {
  await mockEvaluationRuns(page);
  let fail = true;
  await page.route(`**/forecasting/runs/${forecastRun.id}`, route => route.fulfill(fail
    ? { status: 503, json: {} } : { json: forecastRun }));
  await page.goto('/debate-archive?tab=forecasting');
  await page.locator('a.archive-evaluation').click();
  await expect(page.getByRole('alert')).toHaveText('Could not load this saved batch.');
  fail = false;
  await page.getByRole('button', { name: 'Retry' }).click();
  await expect(page.getByText('Saved forecasting question')).toBeVisible();
});

test('a failed evaluation source can be retried while room rows remain accessible', async ({ page }) => {
  await mockEvaluationRuns(page);
  let fail = true;
  let roomRequests = 0;
  await page.route('**/debates?*', route => {
    roomRequests++;
    return route.fulfill({ json: [debate(7)] });
  });
  await page.route('**/evaluations', route => route.fulfill(fail ? { status: 503, json: {} } : { json: [mmluRun] }));
  await page.goto('/debate-archive');
  await expect(page.getByRole('alert')).toHaveText('Could not load MMLU-Pro.');
  await expect(page.getByRole('link', { name: /Archived question 7/ })).toBeVisible();
  fail = false;
  await page.getByRole('button', { name: 'Retry' }).click();
  await expect(page.locator('.archive-row')).toHaveCount(3);
  expect(roomRequests).toBe(1);
});
