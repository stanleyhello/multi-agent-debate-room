// Exercises Evaluation.jsx and DebateControls.jsx through the SPA navigation.
// Mocked evaluation APIs verify baseline reuse, debate settings and transcript/comparison UI.
// No model requests or live dataset/result writes are made by this test.
import { test, expect } from '@playwright/test';

test('prepare MMLU debate from saved baseline, shared controls and comparison transcript', async ({ page }) => {
  test.skip(Boolean(process.env.FRONTEND_URL), 'Local mocked evaluation only.');
  const model = 'openrouter/qwen/qwen3.7-flash';
  const baseline = { id: 'a'.repeat(32), status: 'completed', created_at: '2026-10-28T12:00:00Z',
    configuration: { model, seed: 42, subjects: [] }, summary: { total: 500 } };
  const defaults = { rounds: 2, agent_a_model: model, agent_b_model: model, judge_model: model,
    argument_word_limit: null, first_speaker: 'Agent A', custom_agent_a_prompt: 'Select the best answer.',
    custom_agent_b_prompt: 'Select a different answer.', custom_judge_prompt: 'Determine the correct answer.' };
  let prepared = null;
  await page.route('**/evaluations**', async route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith('/dataset')) return route.fulfill({ json: { ready: true, revision: 'fixed',
      test_count: 12032, validation_count: 70, subjects: ['math'] } });
    if (path.endsWith('/debate-config')) return route.fulfill({ json: defaults });
    if (path.endsWith('/prepare')) {
      const body = route.request().postDataJSON();
      expect(body.mode).toBe('debate');
      expect(body.source_run_id).toBe(baseline.id);
      expect(body.source_limit).toBe(10);
      expect(body.debate.rounds).toBe(2);
      expect(body.debate.agent_a_model).toBe(model);
      expect(body.debate.argument_word_limit).toBeNull();
      expect(body.concurrency).toBe(5);
      prepared = { id: 'b'.repeat(32), mode: 'debate', baseline_run_id: baseline.id,
        created_at: '2026-10-28T13:00:00Z', status: 'pending', shots: 0, sample_id: 'c'.repeat(64),
        configuration: { ...body, subjects: [] }, prompt_version: 'mmlu-pro-debate-v2',
        summary: { total: 10, answered: 0, correct: 0, errors: 0, invalid: 0,
          total_tokens: 0, latency_ms: 0, accuracy: null, subjects: {} }, results: [] };
      return route.fulfill({ status: 201, json: prepared });
    }
    if (path.endsWith('/resume')) {
      prepared.status = 'completed';
      prepared.summary = { ...prepared.summary, answered: 10, correct: 9, accuracy: 0.9,
        total_tokens: 1000, latency_ms: 2000 };
      prepared.results = [{ question_id: 7, category: 'math', question: 'Example question',
        options: ['One', 'Two', 'Three'], answer: 'C', selected_option: 'C', correct: true, status: 'answered',
        response: 'Judge chose C', agent_a_answer: 'A', agent_b_answer: 'B',
        turns: [{ stage_id: '1:Agent A', round: 1, speaker: 'Agent A', model, valid: true, content: 'A opening' },
          { stage_id: '1:Agent B', round: 1, speaker: 'Agent B', model, valid: true, content: 'B opening' },
          { stage_id: 'None:Judge', round: null, speaker: 'Judge', model, valid: true, content: 'Judge chose C' }] }];
      return route.fulfill({ json: prepared });
    }
    if (path.endsWith('/comparison')) return route.fulfill({ json: {
      baseline_run_id: baseline.id, total: 10, provisional: prepared.status !== 'completed',
      baseline_accuracy: 0.8, debate_accuracy: prepared.status === 'completed' ? 0.9 : 0,
      accuracy_change: prepared.status === 'completed' ? 0.1 : -0.8,
      improved: 1, regressed: 0, pending: prepared.status === 'completed' ? 0 : 10,
      baseline_tokens: 100, debate_tokens: 1000, baseline_latency_ms: 1000, debate_latency_ms: 2000,
      rows: [{ question_id: 7, baseline_answer: 'A', baseline_correct: false, baseline_response: 'Original single-agent reasoning',
        debate_answer: 'C', debate_correct: true, debate_status: prepared.status === 'completed' ? 'answered' : 'pending', outcome: 'improved' }],
    } });
    if (path === '/evaluations') return route.fulfill({ json: prepared ? [baseline, prepared] : [baseline] });
    throw new Error(`Unexpected request ${path}`);
  });
  await page.goto('/');
  await page.getByRole('link', { name: 'MMLU Evaluation', exact: true }).click();
  const region = page.getByRole('region', { name: 'MMLU evaluation', exact: true });
  await region.getByLabel('Evaluation format').selectOption('debate');
  await expect(region.getByLabel('Rounds', { exact: true })).toHaveValue('2');
  await expect(region.getByLabel('Word Limit', { exact: true })).toHaveCount(0);
  await region.getByLabel('Question sample', { exact: true }).selectOption(baseline.id);
  await region.getByLabel('Sample scope').selectOption('10');
  await expect(region.getByText('50 calls for this sample.', { exact: false })).toBeVisible();
  await region.getByRole('button', { name: 'Prepare sample without running' }).click();
  await region.getByRole('button', { name: 'Start prepared evaluation' }).click();
  await expect(region.getByRole('region', { name: 'Baseline comparison' })).toContainText('+10.0 points');
  await region.getByText('Question 7 · math · Correct', { exact: true }).click();
  await expect(region.getByText('A selected A · B selected B')).toBeVisible();
  await expect(region.getByText('Judge chose C', { exact: true })).toBeVisible();
  await region.getByText('Single-agent response', { exact: true }).click();
  await expect(region.getByText('Original single-agent reasoning')).toBeVisible();
  await page.screenshot({ path: '/tmp/mmlu-debate-desktop.png', fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.screenshot({ path: '/tmp/mmlu-debate-mobile.png', fullPage: true });
});
