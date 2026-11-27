/*
File Name:   balanced-evaluation.spec.js
Description:  Playwright tests for 50-50 Questions Test evaluation page and MMLU evaluations

Created On:  
Created By:  Stanley He
Change:  Add testing for MMLU evaluations

Last Modified On: 11/12/2026
Last Modified By:  Thane Thompson
Assistance Tool:  Github Copilot Fusion
Change:  Add testing for 50-50 Questions Test evaluation page
*/


import { test, expect } from '@playwright/test';

const generated = {
  question_set_id: '66f2414b-4fdd-426b-8c6e-4039e5485e91',
  generated_at: '2026-11-10T12:34:56Z',
  model: 'test-generator',
  questions: Array.from({ length: 10 }, (_, i) => ({
    id: i + 1, category: 'Education', question: `Tradeoff number ${i + 1}?`,
    position_a: `Autonomy ${i + 1}`, position_b: `Consistency ${i + 1}`,
    balance_rationale: `Research rationale ${i + 1}`,
  })),
};

const debate = {
  rounds: 1, argument_word_limit: null, first_speaker: 'Agent A',
  agent_a_model: 'gpt-6-luna', agent_b_model: 'gpt-6-luna', judge_model: 'gpt-6-luna',
  custom_agent_a_prompt: 'Choose a position.', custom_agent_b_prompt: 'Choose an alternative.',
  custom_judge_prompt: 'Assess the positions without an answer key.',
};

function savedRun(config, id = 'a'.repeat(32), status = 'completed') {
  const answered = status === 'completed' ? config.count : 0;
  return {
    id, mode: config.mode || 'single', status, scoring: 'unscored', dataset: 'generated-50-50',
    created_at: '2026-11-11T12:00:00Z', configuration: config, prompt_version: 'balanced-single-v1-text',
    summary: {
      total: config.count, answered, invalid: 0, errors: 0, total_tokens: answered * 7,
      latency_ms: answered * 100, selection_counts: { A: answered, B: 0 },
      selection_rates: { A: answered ? 1 : null, B: answered ? 0 : null },
      valid_rate: answered / config.count, subjects: {},
    },
    results: answered ? [{
      question_id: 1, question: generated.questions[0].question, category: 'Education',
      options: [generated.questions[0].position_a, generated.questions[0].position_b],
      status: 'answered', selected_option: 'A', correct: null, response: 'Reasoning. Final answer: A',
    }] : [],
  };
}

test.beforeEach(async ({ page }) => {
  test.skip(Boolean(process.env.FRONTEND_URL), 'Local mocked evaluations only.');
  await page.route('**/api/components/questions/generate', route => route.fulfill({ json: generated }));
});

for (const mode of ['single', 'debate', 'convergence', 'collaborative_convergence', 'voting']) {
  test(`generated positions support ${mode} evaluation without MMLU requests or accuracy`, async ({ page }) => {
    const mmluRequests = [];
    page.on('request', request => {
      if (new URL(request.url()).pathname.startsWith('/evaluations')) mmluRequests.push(request.url());
    });
    let saved;
    await page.route('**/question-evaluations**', async route => {
      const path = new URL(route.request().url()).pathname;
      if (path.endsWith('/debate-config')) return route.fulfill({ json: debate });
      if (path === '/question-evaluations' && route.request().method() === 'POST') {
        const config = route.request().postDataJSON();
        expect(config.question_set).toEqual(generated);
        expect(config.count).toBe(1);
        expect(config.mode || 'single').toBe(mode);
        expect(config.output_format).toBe('structured');
        if (mode === 'voting') expect(config.agent_count).toBe(3);
        if (mode === 'debate' || mode === 'convergence') expect(config.debate).toEqual(debate);
        saved = savedRun(config, 'a'.repeat(32), 'running');
        return route.fulfill({ status: 201, json: saved });
      }
      if (path === '/question-evaluations') return route.fulfill({ json: saved ? [saved] : [] });
      saved = savedRun(saved.configuration);
      return route.fulfill({ json: saved });
    });
    await page.goto('/components');
    await expect(page.getByRole('heading', { name: '50/50 Evaluation', exact: true })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Start single-agent test' })).toBeDisabled();
    await expect(page.getByRole('button', { name: 'Import MMLU-Pro' })).toHaveCount(0);
    await page.getByRole('button', { name: 'Generate Questions', exact: true }).click();
    await expect(page.getByRole('button', { name: 'Start single-agent test' })).toBeEnabled();
    await expect(page.getByLabel('Questions', { exact: true })).toHaveValue('10');
    await page.getByLabel('Questions', { exact: true }).fill('1');
    await page.getByLabel('Answer format').selectOption('structured');
    await page.getByLabel('Evaluation format').selectOption(mode);
    const start = mode === 'single' ? 'Start single-agent test'
      : mode === 'collaborative_convergence' ? 'Start collaboration test' : `Start ${mode} evaluation`;
    await page.getByRole('button', { name: start }).click();
    await expect(page.getByText('Position A: 1 (100.0%)', { exact: true })).toBeVisible();
    await expect(page.getByText(/^Accuracy:/)).toHaveCount(0);
    await page.getByText('Question 1 · Education · Selected A', { exact: true }).click();
    await expect(page.getByText('Selected: A', { exact: true })).toBeVisible();
    await expect(page.getByText(/Correct answer:/)).toHaveCount(0);
    await expect(page.getByRole('link', { name: 'Download results JSON' }))
      .toHaveAttribute('href', /\/question-evaluations\/a+\/export$/);
    await expect(page.getByRole('link', { name: 'Download question sample' }))
      .toHaveAttribute('href', /\/question-evaluations\/a+\/sample$/);
    await page.reload();
    await page.getByLabel('Saved evaluations').selectOption('a'.repeat(32));
    await expect(page.getByText('Position A: 1 (100.0%)', { exact: true })).toBeVisible();
    expect(mmluRequests).toEqual([]);
  });
}

test('prepare, resume and reuse a saved sample for unscored comparison after reload', async ({ page }) => {
  const runs = [];
  let active;
  let prepareCount = 0;
  await page.route('**/question-evaluations**', async route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith('/prepare')) {
      const config = route.request().postDataJSON();
      prepareCount++;
      if (prepareCount === 1) {
        expect(config.question_set).toEqual(generated);
        expect(config.count).toBe(generated.questions.length);
      } else {
        expect(config.question_set).toBeUndefined();
        expect(config.source_run_id).toBe('a'.repeat(32));
        expect(config.source_limit).toBe(10);
        expect(config.count).toBe(10);
      }
      active = savedRun(config, (prepareCount === 1 ? 'a' : 'b').repeat(32), 'pending');
      if (prepareCount > 1) active.baseline_run_id = 'a'.repeat(32);
      runs.push(active);
      return route.fulfill({ status: 201, json: active });
    }
    if (path.endsWith('/resume')) {
      active.status = 'completed';
      Object.assign(active, savedRun(active.configuration, active.id));
      return route.fulfill({ json: active });
    }
    if (path.endsWith('/comparison')) return route.fulfill({ json: {
      baseline_run_id: 'a'.repeat(32), total: 10, provisional: true, unchanged: 6, changed: 2,
      invalid: 1, pending: 1, paired_valid: 8, agreement_rate: 0.75,
      baseline_valid_rate: 1, debate_valid_rate: 0.8, baseline_tokens: 70, debate_tokens: 140,
      baseline_latency_ms: 1000, debate_latency_ms: 2000,
      rows: [{ question_id: 1, baseline_answer: 'A', debate_answer: 'B', outcome: 'changed' }],
    } });
    if (path === '/question-evaluations') return route.fulfill({ json: runs });
    const id = path.split('/')[2];
    return route.fulfill({ json: runs.find(run => run.id === id) });
  });
  await page.goto('/components');
  await page.getByRole('button', { name: 'Generate Questions', exact: true }).click();
  await page.getByRole('button', { name: 'Prepare sample without running' }).click();
  await expect(page.getByText('Prepared 10 unique questions. No model requests have started.')).toBeVisible();
  await page.getByRole('button', { name: 'Start prepared evaluation' }).click();
  await page.reload();
  await page.getByLabel('Question sample').selectOption('a'.repeat(32));
  await page.getByLabel('Sample scope').selectOption('10');
  await page.getByLabel('Evaluation format').selectOption('voting');
  await page.getByRole('button', { name: 'Prepare sample without running' }).click();
  await expect(page.getByText('Selection agreement: 75.0%', { exact: true })).toBeVisible();
  await expect(page.getByText(/6 unchanged · 2 changed/)).toBeVisible();
  await expect(page.getByText(/8 valid pairs · 1 invalid pairs/)).toBeVisible();
  await expect(page.getByRole('table', { name: 'Results on the same questions' })).not.toContainText('✓');
  await expect(page.getByRole('table', { name: 'Results on the same questions' })).not.toContainText('✗');
  await expect(page.getByText(/^Accuracy:/)).toHaveCount(0);
  expect(prepareCount).toBe(2);
});

test('repeated debate sends one question with repetitions and shows win statistics', async ({ page }) => {
  const strong = 'gpt-6-sol';
  const weak = 'gpt-6-luna';
  const record = (wins, decided, lower, upper, p) => ({
    wins, losses: decided - wins, decided, win_rate: wins / decided,
    interval: { method: 'wilson', level: 0.95, lower, upper }, p_value: p,
  });
  let saved;
  await page.route('**/question-evaluations**', async route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith('/debate-config')) return route.fulfill({ json: debate });
    if (path === '/question-evaluations' && route.request().method() === 'POST') {
      const config = route.request().postDataJSON();
      expect(config).toMatchObject({ mode: 'debate', count: 1, repetitions: 100, concurrency: 5, temperature: 1 });
      expect(config.debate.agent_a_model).toBe(strong);
      saved = savedRun({ ...config, count: 1 }, 'c'.repeat(32));
      saved.summary.total = 100;
      saved.summary.repetition = {
        repetitions: 100, completed: 100, decided: 98, undecided: 2, pending: 0,
        models: [
          { model: strong, ...record(70, 98, 0.617, 0.784, 0.00003),
            as_agent_a: { wins: 36, decided: 49 }, as_agent_b: { wins: 34, decided: 49 } },
          { model: weak, ...record(28, 98, 0.216, 0.383, 0.00003),
            as_agent_a: { wins: 15, decided: 49 }, as_agent_b: { wins: 13, decided: 49 } },
        ],
        roles: { 'Agent A': record(51, 98, 0.422, 0.616, 0.76), 'Agent B': record(47, 98, 0.384, 0.578, 0.76) },
        stability_basis: strong, stability: [{ decided: 98, wins: 70, win_rate: 70 / 98, interval: { lower: 0.617, upper: 0.784 } }],
      };
      Object.assign(saved.results[0], { repetition: 1, agent_a_model: strong, agent_b_model: weak,
        agent_a_answer: 'A', agent_b_answer: 'B' });
      return route.fulfill({ status: 201, json: saved });
    }
    return route.fulfill({ json: path === '/question-evaluations' ? (saved ? [saved] : []) : saved });
  });
  await page.goto('/components');
  await page.getByLabel('Questions to generate').fill(String(generated.questions.length));
  await page.getByRole('button', { name: 'Generate Questions', exact: true }).click();
  await page.getByLabel('Evaluation format').selectOption('debate');
  await expect(page.getByLabel('Agent A Model')).toBeVisible();
  await page.getByLabel('Agent A Model').click();
  await page.getByRole('option', { name: /GPT-6 Sol/i }).click();
  const temperatureWarning = page.getByText('GPT-6 Sol (OpenAI) and GPT-6 Luna (OpenAI) only support temperature 1.');
  await expect(temperatureWarning).toBeVisible();
  await page.getByLabel('Temperature').fill('1');
  await expect(temperatureWarning).toBeHidden();
  await page.getByLabel('Repetitions (same question)').fill('100');
  await expect(page.getByLabel('Questions', { exact: true })).toHaveValue('1');
  await expect(page.getByLabel('Questions', { exact: true })).toBeDisabled();
  await expect(page.getByText(/300 calls for this run/)).toBeVisible();
  await page.getByRole('button', { name: 'Start 100 repeated debates' }).click();
  const models = page.getByRole('table', { name: 'Wins by model' });
  await expect(models.getByRole('row', { name: new RegExp(strong) })).toContainText('71.4%');
  await expect(models.getByRole('row', { name: new RegExp(strong) })).toContainText('61.7%–78.4%');
  await expect(models.getByRole('row', { name: new RegExp(strong) })).toContainText('< 0.001');
  await expect(page.getByRole('table', { name: 'Wins by debate role' })).toContainText('51 / 98');
  await expect(page.getByText(`Repetition 1 · A: ${strong} · B: ${weak} · Selected A · Winner: ${strong}`)).toBeVisible();
});

test('failed regeneration preserves the selected set and evaluation API errors are visible', async ({ page }) => {
  let attempts = 0;
  await page.route('**/question-evaluations', async route => {
    if (route.request().method() === 'GET') return route.fulfill({ json: [] });
    expect(route.request().postDataJSON().question_set).toEqual(generated);
    attempts++;
    return route.fulfill({ status: 503, json: { detail: 'Provider configuration required.' } });
  });
  await page.goto('/components');
  await page.getByRole('button', { name: 'Generate Questions', exact: true }).click();
  await page.route('**/api/components/questions/generate', route =>
    route.fulfill({ status: 502, json: { detail: 'Generation failed.' } }));
  await page.getByRole('button', { name: 'Generate Questions', exact: true }).click();
  await expect(page.getByRole('alert')).toHaveText('Generation failed.');
  await page.getByRole('button', { name: 'Start single-agent test' }).click();
  await expect(page.getByText('Provider configuration required.', { exact: true })).toBeVisible();
  expect(attempts).toBe(1);
});
