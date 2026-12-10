import { test, expect } from '@playwright/test';

const model = 'openrouter/openai/gpt-oss-120b';
const dataset = { ready: true, question_count: 1471, revision: 'a'.repeat(40), models: [model],
  provider_configured: true, source_url: 'https://huggingface.co/datasets/futuresearch-ai/BTF-3', license: 'CC-BY-NC-4.0' };
const run = { id: 'b'.repeat(32), configuration: { engine: 'single', model }, status: 'pending',
  dataset: 'futuresearch-ai/BTF-3', question_count: 20,
  summary: { mean_brier_completed: null, completion_rate: 0, invalid_count: 0, model_call_attempts: 0, known_cost_usd: 0, cost_missing_calls: 0 },
  results: [{ item_id: 'q1', question: 'Will the event happen?', background: 'Historical background.',
    resolution_criteria: 'Yes if the event happens.', forecast_date: '2026-05-18', probability: null, outcome: null, brier: null, status: 'pending' }], attempts: [] };

test('forecasting explains all formats and previews a Brier score example', async ({ page }) => {
  test.skip(Boolean(process.env.FRONTEND_URL), 'Local mocked forecasting only.');
  const postRequests = [];
  await page.route(/\/forecasting(?:\/|$)/, async route => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (request.method() === 'POST') postRequests.push(path);
    return route.fulfill({ json: path.endsWith('/dataset')
      ? { ready: false } : { runs: [], live_execution_enabled: false } });
  });

  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/forecasting-evaluation');
  await expect(page.getByText('BTF-3 is not loaded on this backend.')).toBeVisible();
  const guide = page.getByRole('region', { name: 'Evaluation modes' });
  const format = page.getByLabel('Evaluation format');
  const modes = ['Single agent', 'Average', 'Revision + Average'];
  await expect(format.locator('option')).toHaveText(modes);
  const formatIcon = format.locator('xpath=ancestor::label').locator('.benchmark-mode-icon');
  await expect(formatIcon).toHaveAttribute('data-mode-icon', 'forecast-single');
  await expect(formatIcon).toHaveCSS('width', '22px');
  await format.selectOption('average');
  await expect(formatIcon).toHaveAttribute('data-mode-icon', 'average');
  await format.selectOption('revision_average');
  await expect(formatIcon).toHaveAttribute('data-mode-icon', 'revision-average');
  await expect(guide.getByRole('listitem')).toHaveCount(modes.length);
  for (const mode of modes) {
    const item = guide.getByRole('listitem').filter({ has: page.getByText(mode, { exact: true }) });
    const icon = item.locator('.benchmark-mode-icon');
    await expect(icon).toHaveAttribute('aria-hidden', 'true');
    await expect(icon).toHaveCSS('width', '36px');
    await expect(icon).toHaveCSS('height', '36px');
  }

  const toggle = page.locator('summary').filter({ hasText: /^Example question$/ });
  const example = page.getByText('Will Riverton’s city council approve its transit budget by July 31?', { exact: true });
  await expect(toggle).toHaveCount(1);
  await expect(example).toBeHidden();
  await toggle.focus();
  await page.keyboard.press('Enter');
  await expect(example).toBeVisible();
  await expect(toggle.locator('..').getByText(/0\.09/)).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.keyboard.press('Space');
  await expect(example).toBeHidden();
  expect(postRequests).toEqual([]);
});

test('minimal page loads BTF-3 with pilot defaults and no old demo or import UI', async ({ page }) => {
  await page.route(/\/forecasting(?:\/|$)/, route => route.fulfill({ json:
    route.request().url().endsWith('/dataset') ? dataset : { runs: [], live_execution_enabled: true } }));
  await page.goto('/forecasting-evaluation');
  await expect(page.getByText(/1,471 binary questions loaded/)).toBeVisible();
  await expect(page.getByLabel('Questions', { exact: true })).toHaveValue('20');
  await expect(page.getByLabel('Sample seed')).toHaveValue('42');
  await expect(page.getByLabel('Model', { exact: true })).toHaveValue(model);
  await expect(page.getByLabel('Reasoning effort')).toBeVisible();
  await expect(page.getByLabel('Reasoning effort')).toHaveValue('medium');
  await expect(page.getByRole('button', { name: 'Try offline demo' })).toHaveCount(0);
  await expect(page.locator('input[type=file]')).toHaveCount(0);
  const mmluLink = page.getByRole('link', { name: 'MMLU', exact: true });
  await expect(mmluLink).toBeVisible();
  await expect(mmluLink).toHaveAttribute('href', '/mmlu-evaluation');
});

test('prepare makes no inference request; explicit Start pilot launches the saved run', async ({ page }) => {
  let prepared = null, starts = 0;
  await page.route(/\/forecasting(?:\/|$)/, route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith('/dataset')) return route.fulfill({ json: dataset });
    if (path.endsWith('/pilot')) {
      prepared = route.request().postDataJSON();
      return route.fulfill({ status: 201, json: run });
    }
    if (path.endsWith('/resume')) {
      starts++;
      return route.fulfill({ status: 202, json: { ...run, status: 'running' } });
    }
    return route.fulfill({ json: { runs: prepared ? [run] : [], live_execution_enabled: true } });
  });
  await page.goto('/forecasting-evaluation');
  await page.getByRole('button', { name: 'Prepare pilot' }).click();
  expect(prepared).toEqual({ count: 20, seed: 42, configuration: { model, engine: 'single', temperature: 0, max_tokens: 30000, reasoning_effort: 'medium' } });
  expect(starts).toBe(0);
  await page.getByText('Will the event happen?', { exact: true }).click();
  await expect(page.getByText('Historical background.', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Start pilot', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Running…' })).toBeDisabled();
  expect(starts).toBe(1);
});

test('saved scores reopen after refresh', async ({ page }) => {
  const completed = { ...run, status: 'completed', summary: { ...run.summary, mean_brier_completed: 0.16, completion_rate: 1, model_call_attempts: 20 },
    results: [{ ...run.results[0], probability: 0.4, outcome: 0, brier: 0.16, status: 'answered', explanation: ['Reason.'] }] };
  await page.route(/\/forecasting(?:\/|$)/, route => {
    const path = new URL(route.request().url()).pathname;
    return route.fulfill({ json: path.endsWith('/dataset') ? dataset : path.includes('/runs/') ? completed : { runs: [completed], live_execution_enabled: true } });
  });
  await page.goto('/forecasting-evaluation');
  await page.getByLabel('Saved runs').selectOption(run.id);
  await expect(page.getByText('Brier: 0.160', { exact: true })).toBeVisible();
  await expect(page.getByRole('cell', { name: '40.0%', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Start pilot', exact: true })).toHaveCount(0);
});

test('prepare errors leave the form usable', async ({ page }) => {
  await page.route(/\/forecasting(?:\/|$)/, route => {
    if (route.request().method() === 'POST') return route.fulfill({ status: 503, json: { detail: 'Storage unavailable.' } });
    return route.fulfill({ json: route.request().url().endsWith('/dataset') ? dataset : { runs: [], live_execution_enabled: false } });
  });
  await page.goto('/forecasting-evaluation');
  await page.getByRole('button', { name: 'Prepare pilot' }).click();
  await expect(page.getByRole('alert')).toHaveText('Storage unavailable.');
  await expect(page.getByRole('button', { name: 'Prepare pilot' })).toBeEnabled();
});

test('saved truncated outputs show the token limit and incomplete forecast status', async ({ page }) => {
  const truncated = { ...run, status: 'completed',
    summary: { ...run.summary, invalid_count: 1, model_call_attempts: 1 },
    results: [{ ...run.results[0], status: 'invalid' }],
    attempts: [{ item_id: 'q1', status: 'invalid', response: '', error: 'Invalid JSON probability, item reference, explanation or completion.',
      metadata: { finish_reason: 'length' }, usage: { completion_tokens: 16384 } }] };
  await page.route(/\/forecasting(?:\/|$)/, route => {
    const path = new URL(route.request().url()).pathname;
    return route.fulfill({ json: path.endsWith('/dataset') ? dataset : path.includes('/runs/') ? truncated : { runs: [truncated], live_execution_enabled: true } });
  });
  await page.goto('/forecasting-evaluation');
  await page.getByLabel('Saved runs').selectOption(run.id);
  await expect(page.locator('.status')).toContainText('Finished with invalid forecasts');
  await expect(page.getByRole('cell', { name: 'Token limit reached', exact: true })).toBeVisible();
  await page.getByText('Will the event happen?', { exact: true }).click();
  await expect(page.getByText('Token limit reached (16384 output tokens, including thinking). No valid final forecast.', { exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Start pilot', exact: true })).toHaveCount(0);
});

test('new model selection handles non-thinking Qwen and medium GPT-oss-120b', async ({ page }) => {
  const qwen = 'openrouter/qwen/qwen3-30b-a3b-instruct-2507';
  const oss = 'openrouter/openai/gpt-oss-120b';
  const gpt = 'openrouter/openai/gpt-5.4';
  const info = { ...dataset, models: [qwen, oss, gpt], model_options: {
    [gpt]: { reasoning: true, supports_temperature: false, default_effort: 'medium', default_max_tokens: 30000, provider: 'openai' },
    [qwen]: { reasoning: false, default_effort: null, default_max_tokens: 30000, provider: 'nebius/fp8' },
    [oss]: { reasoning: true, default_effort: 'medium', default_max_tokens: 30000, provider: 'groq' },
  } };
  const requests = [];
  await page.route(/\/forecasting(?:\/|$)/, route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith('/pilot')) {
      const body = route.request().postDataJSON(); requests.push(body);
      return route.fulfill({ status: 201, json: { ...run, configuration: body.configuration } });
    }
    return route.fulfill({ json: path.endsWith('/dataset') ? info : { runs: [], live_execution_enabled: false } });
  });
  await page.goto('/forecasting-evaluation');
  await page.getByLabel('Model', { exact: true }).selectOption(qwen);
  await page.getByText('Model settings', { exact: true }).click();
  await expect(page.getByLabel('Reasoning effort')).toHaveCount(0);
  await expect(page.getByText('This Instruct model has no thinking mode.')).toBeVisible();
  await page.getByRole('button', { name: 'Prepare pilot' }).click();
  expect(requests[0].configuration.reasoning_effort).toBeNull();
  expect(requests[0].configuration.model).toBe(qwen);
  await page.getByLabel('Model', { exact: true }).selectOption(oss);
  await expect(page.getByLabel('Reasoning effort')).toHaveValue('medium');
  await expect(page.getByLabel('Maximum output tokens (includes thinking)')).toHaveValue('30000');
  await page.getByRole('button', { name: 'Prepare pilot' }).click();
  expect(requests[1].configuration.reasoning_effort).toBe('medium');
  expect(requests[1].configuration.model).toBe(oss);
  await page.getByLabel('Model', { exact: true }).selectOption(gpt);
  await expect(page.getByLabel('Temperature', { exact: true })).toHaveCount(0);
  await expect(page.getByText('Temperature: provider default (not configurable for this model).')).toBeVisible();
  await page.getByRole('button', { name: 'Prepare pilot' }).click();
  expect(requests[2].configuration).toMatchObject({ model: gpt, temperature: null, reasoning_effort: 'medium' });
  await page.getByLabel('Model', { exact: true }).selectOption(oss);
  await expect(page.getByLabel('Temperature', { exact: true })).toHaveValue('0');
});

test('Average configures agents, previews call count and reuses a frozen question set', async ({ page }) => {
  const manifest = 'c'.repeat(64);
  const requests = [];
  const sample = { dataset: dataset.source_url.replace('https://huggingface.co/datasets/', ''),
    manifest_hash: manifest, question_count: 500, seed: 42, split: 'evaluation' };
  await page.route(/\/forecasting(?:\/|$)/, route => {
    const path = new URL(route.request().url()).pathname;
    if (route.request().method() === 'POST') {
      const body = route.request().postDataJSON(); requests.push({ path, body });
      return route.fulfill({ status: 201, json: { ...run, configuration: body.configuration } });
    }
    return route.fulfill({ json: path.endsWith('/dataset') ? dataset : { samples: [sample], runs: [], live_execution_enabled: true } });
  });
  await page.goto('/forecasting-evaluation');
  await expect(page.getByLabel('Number of agents')).toHaveCount(0);
  await page.getByLabel('Evaluation format').selectOption('average');
  await expect(page.getByLabel('Reasoning effort')).toBeVisible();
  await page.getByLabel('Reasoning effort').selectOption('high');
  await expect(page.getByLabel('Number of agents')).toHaveValue('3');
  await page.getByLabel('Number of agents').fill('5');
  await expect(page.getByText('Preview 20 questions before starting 100 paid model calls.')).toBeVisible();
  await page.getByRole('button', { name: 'Prepare pilot' }).click();
  expect(requests[0].body.configuration).toMatchObject({ engine: 'average', agent_count: 5, reasoning_effort: 'high' });
  await page.getByLabel('Question set').selectOption(manifest);
  await expect(page.getByText('Preview 500 questions before starting 2500 paid model calls.')).toBeVisible();
  await expect(page.getByLabel('Sample seed')).toHaveCount(0);
  await page.getByRole('button', { name: 'Prepare pilot' }).click();
  expect(requests[1].path).toBe('/forecasting/runs');
  expect(requests[1].body.manifest_hash).toBe(manifest);
  expect(requests[1].body).not.toHaveProperty('count');
  await page.getByLabel('Evaluation format').selectOption('single');
  await page.getByRole('button', { name: 'Prepare pilot' }).click();
  expect(requests[2].body.configuration.engine).toBe('single');
  expect(requests[2].body.configuration).not.toHaveProperty('agent_count');
  expect(requests).toHaveLength(3);
});

test('Average displays the aggregate and individual agent probabilities on reopen', async ({ page }) => {
  const completed = { ...run, status: 'completed', configuration: { ...run.configuration, engine: 'average', agent_count: 2 },
    results: [{ ...run.results[0], probability: 0.4, initial_forecasts: [0.1, 0.7], explanation: ['First rationale.', 'Second rationale.'], status: 'answered' }] };
  await page.route(/\/forecasting(?:\/|$)/, route => {
    const path = new URL(route.request().url()).pathname;
    return route.fulfill({ json: path.endsWith('/dataset') ? dataset : path.includes('/runs/') ? completed : { runs: [completed], live_execution_enabled: true } });
  });
  await page.goto('/forecasting-evaluation');
  const savedRuns = page.getByLabel('Saved runs');
  await savedRuns.selectOption(run.id);
  await expect(savedRuns.locator('xpath=ancestor::label').locator('[data-mode-icon="average"]')).toBeVisible();
  const status = page.locator('#saved-run .status');
  await expect(status.locator('[data-mode-icon="average"]')).toBeVisible();
  await expect(status).toContainText('Average · 2 agents');
  await expect(page.getByRole('cell', { name: '40.0%', exact: true })).toBeVisible();
  await page.getByText('Will the event happen?', { exact: true }).click();
  await expect(page.getByText('Agent 1: 10.0%', { exact: false })).toBeVisible();
  await expect(page.getByText('Agent 2: 70.0%', { exact: false })).toBeVisible();
});

test('Revision + Average previews both rounds and prepares without starting', async ({ page }) => {
  const requests = [];
  await page.route(/\/forecasting(?:\/|$)/, route => {
    const path = new URL(route.request().url()).pathname;
    if (route.request().method() === 'POST') {
      const body = route.request().postDataJSON(); requests.push({ path, body });
      return route.fulfill({ status: 201, json: { ...run, configuration: body.configuration } });
    }
    return route.fulfill({ json: path.endsWith('/dataset') ? dataset : { runs: [], live_execution_enabled: true } });
  });
  await page.goto('/forecasting-evaluation');
  await page.getByLabel('Evaluation format').selectOption('revision_average');
  await expect(page.getByLabel('Number of agents')).toHaveValue('3');
  await expect(page.getByLabel('Number of agents')).toHaveAttribute('min', '2');
  await expect(page.getByLabel('Reasoning effort')).toHaveValue('medium');
  await expect(page.getByText('Preview 20 questions before starting 120 paid model calls.')).toBeVisible();
  await page.getByLabel('Number of agents').fill('5');
  await expect(page.getByText('Preview 20 questions before starting 200 paid model calls.')).toBeVisible();
  await page.getByRole('button', { name: 'Prepare pilot' }).click();
  expect(requests).toHaveLength(1);
  expect(requests[0].path).toBe('/forecasting/pilot');
  expect(requests[0].body.configuration).toMatchObject({ engine: 'revision_average', agent_count: 5, model, reasoning_effort: 'medium' });
  await expect(page.locator('.status')).toContainText('Revision + Average · 5 agents');
  await expect(page.getByRole('button', { name: 'Start pilot', exact: true })).toBeVisible();
});

test('Revision + Average reopens both rounds, their explanations and the revised mean', async ({ page }) => {
  const completed = { ...run, status: 'completed', configuration: { ...run.configuration, engine: 'revision_average', agent_count: 2 },
    results: [{ ...run.results[0], probability: 0.5, initial_mean: 0.4, initial_forecasts: [0.1, 0.7],
      revised_forecasts: [0.4, 0.6], initial_explanations: ['First initial evidence.', 'Second initial evidence.'],
      explanation: ['First revision reason.', 'Second revision reason.'], status: 'answered' }] };
  await page.route(/\/forecasting(?:\/|$)/, route => {
    const path = new URL(route.request().url()).pathname;
    return route.fulfill({ json: path.endsWith('/dataset') ? dataset : path.includes('/runs/') ? completed : { runs: [completed], live_execution_enabled: true } });
  });
  await page.goto('/forecasting-evaluation');
  await page.getByLabel('Saved runs').selectOption(run.id);
  await expect(page.locator('.status')).toContainText('Revision + Average · 2 agents');
  await expect(page.getByRole('cell', { name: '50.0%', exact: true })).toBeVisible();
  await page.getByText('Will the event happen?', { exact: true }).click();
  await expect(page.getByText('Initial mean: 40.0% · Revised mean: 50.0%', { exact: true })).toBeVisible();
  await expect(page.getByText('Agent 1 initial: 10.0% · First initial evidence.', { exact: true })).toBeVisible();
  await expect(page.getByText('Agent 1 revised: 40.0% · First revision reason.', { exact: true })).toBeVisible();
  await expect(page.getByText('Agent 2 initial: 70.0% · Second initial evidence.', { exact: true })).toBeVisible();
  await expect(page.getByText('Agent 2 revised: 60.0% · Second revision reason.', { exact: true })).toBeVisible();
});

test('paid launch sends the session issued by PIN sign-in', async ({ page }) => {
  test.skip(Boolean(process.env.FRONTEND_URL), 'Exercises the local authenticated launch flow without model calls.');
  let authorization;
  await page.route('**/login', route => {
    if (route.request().method() !== 'POST') return route.continue();
    return route.fulfill({ json: { status: 'ok', forecasting_token: 'test-token',
      forecasting_expires_at: Math.floor(Date.now() / 1000) + 3600 } });
  });
  await page.route(/\/forecasting(?:\/|$)/, route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith('/dataset')) return route.fulfill({ json: dataset });
    if (path.endsWith('/resume')) {
      authorization = route.request().headers().authorization;
      return route.fulfill({ status: 202, json: { ...run, status: 'running' } });
    }
    return route.fulfill({ json: path.includes('/runs/') ? run : {
      runs: [run], live_execution_enabled: true, paid_sign_in_required: true,
    } });
  });
  await page.goto('/forecasting-evaluation');
  await page.getByLabel('Saved runs').selectOption(run.id);
  await expect(page.getByRole('button', { name: 'Start pilot', exact: true })).toBeDisabled();
  await page.getByRole('link', { name: 'Sign in to launch paid forecasts' }).click();
  await page.getByLabel('6-digit PIN').fill('123456');
  await page.getByRole('button', { name: 'Continue' }).click();
  await expect(page).toHaveURL(/\/forecasting-evaluation$/);
  await page.getByLabel('Saved runs').selectOption(run.id);
  await page.getByRole('button', { name: 'Start pilot', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Running…' })).toBeDisabled();
  expect(authorization).toBe('Bearer test-token');
});
