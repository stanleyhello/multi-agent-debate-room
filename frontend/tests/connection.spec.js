import { test, expect } from '@playwright/test';

test('app loads and backend health is reachable', async ({ page }) => {
  if (!process.env.FRONTEND_URL) {
    await page.route('**/health', route => route.fulfill({ json: { status: 'ok' } }));
  }
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Debate Room', exact: true })).toBeVisible();
  const apiUrl = process.env.API_URL || 'http://127.0.0.1:8080';
  const result = await page.evaluate(async url => {
    const response = await fetch(`${url}/health`);
    return { status: response.status, body: await response.json() };
  }, apiUrl);
  expect(result).toEqual({ status: 200, body: { status: 'ok' } });
});

test('question and rounds produce a transcript and verdict', async ({ page }) => {
  test.skip(Boolean(process.env.FRONTEND_URL), 'Local mocked debate only.');
  await page.route('**/debate', async route => {
    expect(route.request().postDataJSON()).toEqual({
      question: 'Should transit be free?',
      rounds: 2,
      agent_a_model: 'gpt-6-luna',
      agent_b_model: 'gpt-6-luna',
      judge_model: 'gpt-6-luna',
      argument_word_limit: 300,
      first_speaker: 'Agent A',
      custom_agent_a_prompt: expect.stringContaining('Agent A'),
      custom_agent_b_prompt: expect.stringContaining('Agent B'),
      custom_judge_prompt: expect.stringContaining('impartial judge'),
    });
    const messages = [];
    for (let round = 1; round <= 2; round++) {
      for (const speaker of ['Agent A', 'Agent B']) {
        messages.push({ type: 'message', round, speaker, content: `${speaker} argument ${round}` });
      }
    }
    messages.push({ type: 'message', speaker: 'Judge', content: 'Verdict: Tie\nBoth sides made useful points.' }, { type: 'done' });
    await route.fulfill({ contentType: 'application/x-ndjson', body: messages.map(JSON.stringify).join('\n') + '\n' });
  });
  await page.goto('/');
  await expect(page.getByRole('button', { name: 'Start debate' })).toBeDisabled();
  await page.getByLabel('Question or proposition').fill('Should transit be free?');
  await page.getByLabel('Rounds').fill('2');
  await page.getByRole('button', { name: 'Start debate' }).click();
  await expect(page.getByRole('status')).toHaveText('Debate complete.');
  await expect(page.locator('article')).toHaveCount(5);
  await expect(page.getByRole('region', { name: 'Debate transcript' }).getByText('Verdict: Tie', { exact: false })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Start debate' })).toBeEnabled();
});

test('failed later turn preserves completed contributions', async ({ page }) => {
  test.skip(Boolean(process.env.FRONTEND_URL), 'Local mocked debate only.');
  await page.route('**/debate', route => route.fulfill({
    contentType: 'application/x-ndjson',
    body: JSON.stringify({ type: 'message', speaker: 'Agent A', round: 1, content: 'Completed argument.' }) + '\n'
      + JSON.stringify({ type: 'error', message: 'OpenAI usage limit reached.' }) + '\n',
  }));
  await page.goto('/');
  await page.getByLabel('Question or proposition').fill('Should transit be free?');
  await page.getByRole('button', { name: 'Start debate' }).click();
  await expect(page.getByRole('alert')).toHaveText('OpenAI usage limit reached.');
  await expect(page.getByText('Completed argument.')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Start debate' })).toBeEnabled();
});

test('missing API key gives setup instructions', async ({ page }) => {
  test.skip(Boolean(process.env.FRONTEND_URL), 'Local mocked debate only.');
  await page.route('**/debate', route => route.fulfill({ status: 503,
    json: { detail: 'Add your OpenAI API key to backend/.env, then restart the backend.' } }));
  await page.goto('/');
  await page.getByLabel('Question or proposition').fill('Should transit be free?');
  await page.getByRole('button', { name: 'Start debate' }).click();
  await expect(page.getByRole('alert')).toContainText('backend/.env');
});
