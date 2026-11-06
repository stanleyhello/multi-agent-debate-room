// Exercises the convergence path in Evaluation.jsx using mocked evaluation APIs.
// Verifies independent opening settings and the saved agreement-versus-judge presentation.
// Backend protocol behavior is covered separately in backend/test_mmlu_debate.py.
import { test, expect } from '@playwright/test';

test('Convergence selects independently and displays agreement versus judged paths', async ({ page }) => {
  test.skip(Boolean(process.env.FRONTEND_URL), 'Local mocked evaluation only.');
  const model = 'openrouter/qwen/qwen3.7-flash';
  const defaults = { rounds: 2, agent_a_model: model, agent_b_model: model, judge_model: model,
    argument_word_limit: null, first_speaker: 'Agent A', custom_agent_a_prompt: 'Choose the best answer.',
    custom_agent_b_prompt: 'Choose an alternative.', custom_judge_prompt: 'Determine the correct answer.' };
  let saved = null;
  const turn = (speaker, round, letter) => ({ stage_id: `${round}:${speaker}`, speaker, round, model,
    selected_option: letter, valid: true, content: `${speaker} selects ${letter}` });
  await page.route('**/evaluations**', async route => {
    const url = new URL(route.request().url());
    const path = url.pathname;
    if (path.endsWith('/dataset')) return route.fulfill({ json: { ready: true, revision: 'fixed',
      test_count: 12032, validation_count: 70, subjects: ['math'] } });
    if (path.endsWith('/debate-config')) return route.fulfill({ json: { ...defaults,
      custom_agent_b_prompt: url.searchParams.get('mode') === 'convergence' ? 'Choose the best answer independently.' : 'Choose an alternative.' } });
    if (path.endsWith('/prepare')) {
      const body = route.request().postDataJSON();
      expect(body.mode).toBe('convergence');
      expect(body.debate.custom_agent_b_prompt).toContain('independently');
      expect(body.debate.argument_word_limit).toBeNull();
      saved = { id: 'a'.repeat(32), mode: 'convergence', status: 'pending', created_at: '2026-10-29T12:00:00Z',
        configuration: body, shots: 0, prompt_version: 'mmlu-pro-convergence-v1',
        summary: { total: 2, answered: 0, correct: 0, accuracy: null, invalid: 0, errors: 0,
          total_tokens: 0, latency_ms: 0, subjects: {} }, results: [] };
      return route.fulfill({ status: 201, json: saved });
    }
    if (path.endsWith('/resume')) {
      saved.status = 'completed';
      saved.summary = { ...saved.summary, answered: 2, correct: 1, accuracy: 0.5,
        agreement_count: 1, disagreement_count: 1, judge_completed: 1, total_tokens: 70 };
      saved.results = [
        { question_id: 1, question: 'Agreement example', category: 'math', options: ['One', 'Two', 'Three'],
          status: 'answered', answer: 'C', selected_option: 'A', correct: false, resolution: 'agreement',
          agent_a_answer: 'A', agent_b_answer: 'A', turns: [turn('Agent A', 1, 'A'), turn('Agent B', 1, 'A')] },
        { question_id: 2, question: 'Disagreement example', category: 'math', options: ['One', 'Two', 'Three'],
          status: 'answered', answer: 'C', selected_option: 'C', correct: true, resolution: 'judge',
          agent_a_answer: 'A', agent_b_answer: 'B', turns: [turn('Agent A', 1, 'A'), turn('Agent B', 1, 'B'),
            turn('Agent A', 2, 'A'), turn('Agent B', 2, 'B'), turn('Judge', null, 'C')] },
      ];
      return route.fulfill({ json: saved });
    }
    if (path === '/evaluations') return route.fulfill({ json: saved ? [saved] : [] });
    throw new Error(`Unexpected ${path}`);
  });
  await page.goto('/');
  await page.getByRole('link', { name: 'MMLU Evaluation', exact: true }).click();
  const region = page.getByRole('region', { name: 'MMLU evaluation', exact: true });
  await region.getByLabel('Evaluation format').selectOption('debate');
  await expect(region.getByLabel('Agent B Prompt')).toHaveValue('Choose an alternative.');
  await region.getByLabel('Evaluation format').selectOption('convergence');
  await expect(region.getByLabel('Agent B Prompt')).toHaveValue('Choose the best answer independently.');
  await expect(region.getByLabel('Word Limit', { exact: true })).toHaveCount(0);
  await region.getByLabel('Questions', { exact: true }).fill('2');
  await expect(region.getByText('2 model calls when agents agree;', { exact: false })).toBeVisible();
  await region.getByRole('button', { name: 'Prepare sample without running' }).click();
  await region.getByRole('button', { name: 'Start prepared evaluation' }).click();
  await expect(region.getByText('Initial agreement: 1 · Initial disagreement: 1 · Judge completed: 1')).toBeVisible();
  const agreed = region.locator('details').filter({ has: page.locator('summary', { hasText: 'Question 1 · math · Incorrect' }) });
  await agreed.locator('summary').first().click();
  await expect(agreed.getByText('Resolved by independent agreement. No judge was called.')).toBeVisible();
  await expect(agreed.getByRole('heading', { name: /^Judge/ })).toHaveCount(0);
  const debated = region.locator('details').filter({ has: page.locator('summary', { hasText: 'Question 2 · math · Correct' }) });
  await debated.locator('summary').first().click();
  await expect(debated.getByText('Initial disagreement led to debate and a judge decision.')).toBeVisible();
  await expect(debated.getByRole('heading', { name: /^Judge/ })).toHaveCount(1);
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.screenshot({ path: '/tmp/mmlu-convergence-mobile.png', fullPage: true });
});
