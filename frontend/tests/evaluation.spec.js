/*
File Name:   evaluation.spec.js
Description:  Playwright tests for evaluation testing
Exercises Evaluation.jsx through App.tsx routing with mocked /evaluations APIs.
Covers voting, import/resume, frozen samples and setup errors without paid inference.
Playwright supplies the local login state; tests skip deployed targets to avoid writes.

Created On:  
Created By:  Stanley He

Last Modified On: 11/12/2026
Last Modified By:  Thane Thompson
Assistance Tool:  Github Copilot Fusion
Change:  Add Playwright elements for 50-50 Questions Test evaluation page
*/

import { test, expect } from '@playwright/test';

test('MMLU explains all formats and previews a question before the dataset is loaded', async ({ page }) => {
  test.skip(Boolean(process.env.FRONTEND_URL), 'Local mocked evaluation only.');
  const model = 'openrouter/qwen/qwen3.7-flash';
  const debateSettings = {
    rounds: 2, first_speaker: 'Agent A', argument_word_limit: null,
    agent_a_model: model, agent_b_model: model, judge_model: model,
    custom_agent_a_prompt: 'Choose the best answer.',
    custom_agent_b_prompt: 'Explain your choice.',
    custom_judge_prompt: 'Determine the correct answer.',
  };
  const postRequests = [];
  await page.route('**/evaluations**', async route => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (request.method() === 'POST') postRequests.push(path);
    if (path.endsWith('/dataset')) return route.fulfill({ json: { ready: false } });
    if (path.endsWith('/debate-config')) return route.fulfill({ json: debateSettings });
    return route.fulfill({ json: [] });
  });

  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/mmlu-evaluation');
  await expect(page.getByRole('button', { name: 'Import MMLU-Pro' })).toBeEnabled();
  const guide = page.getByRole('region', { name: 'Evaluation modes' });
  const format = page.getByLabel('Evaluation format');
  const modes = ['Single agent', 'Debate', 'Convergence', 'Collaborative Convergence', 'Voting'];
  await expect(format.locator('option')).toHaveText(modes);
  const formatIcon = format.locator('xpath=ancestor::label').locator('.benchmark-mode-icon');
  await expect(formatIcon).toHaveAttribute('data-mode-icon', 'mmlu-single');
  await expect(formatIcon).toHaveCSS('width', '22px');
  await expect(guide.getByRole('listitem')).toHaveCount(modes.length);
  for (const mode of modes) {
    const item = guide.getByRole('listitem').filter({ has: page.getByText(mode, { exact: true }) });
    const icon = item.locator('.benchmark-mode-icon');
    await expect(icon).toHaveAttribute('aria-hidden', 'true');
    await expect(icon).toHaveCSS('width', '36px');
    await expect(icon).toHaveCSS('height', '36px');
  }
  await expect(guide.getByRole('listitem').filter({ has: page.getByText('Voting', { exact: true }) })
    .locator('.benchmark-mode-icon circle')).toHaveCount(5);

  const toggle = page.locator('summary').filter({ hasText: /^Example question$/ });
  const example = page.getByText(/Two fair six-sided dice/);
  await expect(toggle).toHaveCount(1);
  await expect(example).toBeHidden();
  await toggle.focus();
  await page.keyboard.press('Enter');
  await expect(example).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.keyboard.press('Space');
  await expect(example).toBeHidden();
  expect(postRequests).toEqual([]);

  const settings = format.locator('xpath=ancestor::form');
  const judgeModel = settings.getByRole('combobox', { name: 'Judge Model' });
  const debateHelp = settings.getByText(/must select a different answer/);
  await format.selectOption('collaborative_convergence');
  await expect(formatIcon).toHaveAttribute('data-mode-icon', 'collaborative-convergence');
  await expect(settings.getByText(/Up to 4 model calls per question before retries/)).toBeVisible();
  await expect(debateHelp).toHaveCount(0);
  await expect(judgeModel).toHaveCount(0);
  await format.selectOption('debate');
  await expect(formatIcon).toHaveAttribute('data-mode-icon', 'debate');
  await expect(debateHelp).toBeVisible();
  await expect(judgeModel).toBeVisible();
});

test('voting configures independent agents and displays saved votes and ties', async ({ page }) => {
  test.skip(Boolean(process.env.FRONTEND_URL), 'Local mocked evaluation only.');
  let saved = null;
  await page.route('**/evaluations**', async route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith('/dataset')) return route.fulfill({ json: {
      ready: true, revision: 'fixed', test_count: 12032, subjects: ['math'],
    } });
    if (path === '/evaluations' && route.request().method() === 'POST') {
      const config = route.request().postDataJSON();
      expect(config.mode).toBe('voting');
      expect(config.agent_count).toBe(4);
      expect(config.debate).toBeUndefined();
      saved = { id: 'f'.repeat(32), mode: 'voting', status: 'completed', created_at: '2026-11-04T12:00:00Z',
        configuration: config, prompt_version: 'mmlu-pro-voting-v1',
        summary: { total: 1, answered: 1, correct: 1, invalid: 0, errors: 0, accuracy: 1,
          total_tokens: 40, latency_ms: 400, tie_count: 1, invalid_votes: 0, subjects: {} },
        results: [{ question_id: 1, category: 'math', question: 'Test question', options: ['One', 'Two'],
          answer: 'B', selected_option: 'B', correct: true, status: 'answered',
          vote_counts: { A: 2, B: 2 }, valid_vote_count: 4, tie_broken: true, tied_options: ['A', 'B'],
          votes: [{ agent_index: 1, selected_option: 'A', response: 'Independent solution. Final answer: A' }] }],
      };
      return route.fulfill({ status: 201, json: saved });
    }
    return route.fulfill({ json: path === '/evaluations' ? (saved ? [saved] : []) : saved });
  });
  await page.goto('/about');
  await page.getByRole('link', { name: 'MMLU', exact: true }).click();
  await page.getByLabel('Evaluation format').selectOption('voting');
  await expect(page.getByLabel('Number of voting agents')).toHaveValue('3');
  await page.getByLabel('Number of voting agents').fill('4');
  await page.getByLabel('Questions', { exact: true }).fill('1');
  await expect(page.getByLabel('Evaluation model')).toBeVisible();
  await page.getByRole('button', { name: 'Start voting evaluation' }).click();
  await expect(page.getByText('Accuracy: 100.0%', { exact: true })).toBeVisible();
  await page.getByText('Question 1 · math · Correct', { exact: true }).click();
  await expect(page.getByText(/Tie between A, B resolved by seeded random choice/)).toBeVisible();
  await page.getByText('Agent 1 · A', { exact: true }).click();
  await expect(page.getByText('Independent solution. Final answer: A', { exact: true })).toBeVisible();
  await page.reload();
  await page.getByRole('link', { name: 'MMLU', exact: true }).click();
  const savedEvaluations = page.getByLabel('Saved evaluations');
  await savedEvaluations.selectOption('f'.repeat(32));
  await expect(savedEvaluations.locator('xpath=ancestor::label').locator('[data-mode-icon="voting"]')).toBeVisible();
  await expect(page.locator('#saved-run [data-mode-icon="voting"]')).toBeVisible();
  await expect(page.getByText(/4 voting agents · Seeded random tie-breaker/)).toBeVisible();
});

test('zero-shot evaluation imports, runs, reloads and resumes saved results', async ({ page }) => {
  test.skip(Boolean(process.env.FRONTEND_URL), 'Local mocked evaluation only.');
  let ready = false;
  let saved = null;
  const info = { ready: true, revision: 'fixed-revision', test_count: 12032, validation_count: 70, subjects: ['math'] };
  await page.route('**/evaluations**', async route => {
    const url = new URL(route.request().url());
    const path = url.pathname;
    if (path.endsWith('/dataset')) {
      if (route.request().method() === 'POST') ready = true;
      return route.fulfill({ json: ready ? info : { ready: false } });
    }
    if (path === '/evaluations' && route.request().method() === 'POST') {
      expect(route.request().postDataJSON()).toEqual({ model: 'openrouter/meta-llama/llama-3.1-8b-instruct', count: 2, seed: 42,
        subjects: ['math'], temperature: 0, max_tokens: 16384, concurrency: 5, output_format: 'structured' });
      saved = { id: 'a'.repeat(32), created_at: '2026-10-28T12:00:00Z', status: 'running',
        configuration: { model: 'openrouter/meta-llama/llama-3.1-8b-instruct', seed: 42, output_format: 'structured' }, prompt_version: 'mmlu-pro-single-structured-v1', shots: 0,
        summary: { total: 2, answered: 0, correct: 0, invalid: 0, errors: 0, accuracy: null,
          total_tokens: 0, latency_ms: 0, subjects: { math: { total: 2, answered: 0, correct: 0, accuracy: null } } }, results: [] };
      return route.fulfill({ status: 201, json: saved });
    }
    if (path === '/evaluations') return route.fulfill({ json: saved ? [saved] : [] });
    if (path.endsWith('/resume')) {
      saved.status = 'completed';
      saved.summary = { ...saved.summary, answered: 2, correct: 1, invalid: 1, accuracy: 0.5, total_tokens: 20,
        subjects: { math: { total: 2, answered: 2, correct: 1, accuracy: 0.5 } } };
    } else {
      saved.status = 'interrupted';
    }
    return route.fulfill({ json: saved });
  });
  await page.goto('/about');
  await page.getByRole('link', { name: 'MMLU', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Start single-agent test' })).toBeDisabled();
  await page.getByRole('button', { name: 'Import MMLU-Pro' }).click();
  await expect(page.getByText('12,032 test questions · Zero-shot')).toBeVisible();
  await page.getByLabel('Evaluation model').selectOption({ label: 'Llama 3.1 8B Instruct (OpenRouter)' });
  await page.getByLabel('Answer format').selectOption('structured');
  await expect(page.getByLabel('Questions', { exact: true })).toHaveValue('500');
  await page.getByLabel('Questions', { exact: true }).fill('2');
  await page.getByLabel('Subject', { exact: true }).selectOption('math');
  await page.getByRole('button', { name: 'Start single-agent test' }).click();
  await expect(page.getByRole('button', { name: 'Resume unfinished questions' })).toBeVisible();
  await page.reload();
  await page.getByRole('link', { name: 'MMLU', exact: true }).click();
  await page.getByLabel('Saved evaluations').selectOption('a'.repeat(32));
  await page.getByRole('button', { name: 'Resume unfinished questions' }).click();
  await expect(page.getByText('Accuracy: 50.0%', { exact: true })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Download results JSON' })).toHaveAttribute('href', /\/export$/);
  await page.screenshot({ path: '/tmp/mmlu-pro-evaluation-desktop.png', fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.getByRole('button', { name: 'Start single-agent test' })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.screenshot({ path: '/tmp/mmlu-pro-evaluation-mobile.png', fullPage: true });
});

test('prepare a 500-question sample without starting inference and reuse it', async ({ page }) => {
  test.skip(Boolean(process.env.FRONTEND_URL), 'Local mocked evaluation only.');
  const runs = [];
  let preparedRequests = 0;
  await page.route('**/evaluations**', async route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith('/dataset')) return route.fulfill({ json: {
      ready: true, revision: 'fixed', test_count: 12032, validation_count: 70, subjects: ['math'] } });
    if (route.request().method() === 'POST') {
      expect(path).toBe('/evaluations/prepare');
      const payload = route.request().postDataJSON();
      expect(payload.count).toBe(500);
      expect(payload.concurrency).toBe(5);
      expect(payload.max_tokens).toBe(16384);
      if (preparedRequests > 0) expect(payload.source_run_id).toBe('a'.repeat(32));
      preparedRequests += 1;
      const run = { id: (preparedRequests === 1 ? 'a' : 'b').repeat(32), sample_id: 'c'.repeat(64),
        created_at: '2026-10-28T12:00:00Z', status: 'pending', configuration: { ...payload, subjects: [] },
        prompt_version: 'mmlu-pro-zero-shot-v1', shots: 0, results: [],
        summary: { total: 500, answered: 0, correct: 0, invalid: 0, errors: 0, accuracy: null,
          total_tokens: 0, latency_ms: 0, subjects: {} } };
      runs.push(run);
      return route.fulfill({ status: 201, json: run });
    }
    return route.fulfill({ json: runs });
  });
  await page.goto('/about');
  await page.getByRole('link', { name: 'MMLU', exact: true }).click();
  await page.getByRole('button', { name: 'Prepare sample without running' }).click();
  await expect(page.getByText('Prepared 500 unique questions. No model requests have started.')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Start prepared evaluation' })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Download question sample' })).toHaveAttribute('href', /\/sample$/);
  await page.getByRole('button', { name: 'Use these questions for another run' }).click();
  await expect(page.getByLabel('Questions', { exact: true })).toBeDisabled();
  await expect(page.getByLabel('Sample seed')).toBeDisabled();
  await page.getByRole('button', { name: 'Prepare sample without running' }).click();
  expect(preparedRequests).toBe(2);
});

test('evaluation setup errors are visible without losing settings', async ({ page }) => {
  test.skip(Boolean(process.env.FRONTEND_URL), 'Local mocked evaluation only.');
  await page.route('**/evaluations**', async route => {
    if (route.request().method() === 'POST') return route.fulfill({ status: 503, json: { detail: 'Add OPENROUTER_API_KEY to backend/.env, then restart the backend.' } });
    return route.fulfill({ json: route.request().url().endsWith('/dataset')
      ? { ready: true, revision: 'fixed', test_count: 12032, validation_count: 70, subjects: ['math'] } : [] });
  });
  await page.goto('/about');
  await page.getByRole('link', { name: 'MMLU', exact: true }).click();
  await page.getByLabel('Questions', { exact: true }).fill('3');
  await page.getByRole('button', { name: 'Start single-agent test' }).click();
  await expect(page.getByRole('alert')).toContainText('OPENROUTER_API_KEY');
  await expect(page.getByLabel('Questions', { exact: true })).toHaveValue('3');
});
