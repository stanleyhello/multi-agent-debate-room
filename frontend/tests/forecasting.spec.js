import { test, expect } from '@playwright/test';

const model = 'openrouter/openai/gpt-oss-20b';
const dataset = { ready: true, question_count: 1471, revision: 'a'.repeat(40), models: [model],
  provider_configured: true, source_url: 'https://huggingface.co/datasets/futuresearch-ai/BTF-3', license: 'CC-BY-NC-4.0' };
const run = { id: 'b'.repeat(32), configuration: { engine: 'single', model }, status: 'pending',
  dataset: 'futuresearch-ai/BTF-3', question_count: 20,
  summary: { mean_brier_completed: null, completion_rate: 0, invalid_count: 0, model_call_attempts: 0, known_cost_usd: 0, cost_missing_calls: 0 },
  results: [{ item_id: 'q1', question: 'Will the event happen?', background: 'Historical background.',
    resolution_criteria: 'Yes if the event happens.', forecast_date: '2026-05-18', probability: null, outcome: null, brier: null, status: 'pending' }], attempts: [] };

test('minimal page loads BTF-3 with pilot defaults and no old demo or import UI', async ({ page }) => {
  await page.route(/\/forecasting(?:\/|$)/, route => route.fulfill({ json:
    route.request().url().endsWith('/dataset') ? dataset : { runs: [], live_execution_enabled: true } }));
  await page.goto('/forecasting-evaluation');
  await expect(page.getByText(/1,471 binary questions loaded/)).toBeVisible();
  await expect(page.getByLabel('Questions', { exact: true })).toHaveValue('20');
  await expect(page.getByLabel('Sample seed')).toHaveValue('42');
  await expect(page.getByRole('button', { name: 'Try offline demo' })).toHaveCount(0);
  await expect(page.locator('input[type=file]')).toHaveCount(0);
  await expect(page.getByRole('link', { name: 'MMLU Evaluation', exact: true })).toBeVisible();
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
  expect(prepared).toEqual({ count: 20, seed: 42, configuration: { model, engine: 'single', temperature: 0, max_tokens: 4096, reasoning_effort: 'low' } });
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
  const info = { ...dataset, models: [model, qwen, oss], model_options: {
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
});
