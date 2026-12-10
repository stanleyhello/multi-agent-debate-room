import { test, expect } from '@playwright/test';

const configurationPath = '/enhanced-debate/configuration';
const roomPath = '/enhanced-debate/room';
const analysisPath = '/enhanced-debate/analysis';
const completedMessages = [
  { type: 'message', speaker: 'Agent B', round: 1, model: 'gemini/gemini-3.5-flash-lite', content: 'Against.\nSecond point.',
    usage: { prompt_tokens: 10, completion_tokens: 4, total_tokens: 14 } },
  { type: 'message', speaker: 'Agent A', round: 1, model: 'claude-haiku-5-5', content: 'For this idea.',
    usage: { prompt_tokens: 20, completion_tokens: 6, total_tokens: 26 } },
  { type: 'message', speaker: 'Judge', model: 'gpt-6-sol', content: 'Verdict: Tie\nMore evidence needed.',
    usage: { prompt_tokens: 30, completion_tokens: 8, total_tokens: 38 } },
];

function fulfillEvents(route, events) {
  return route.fulfill({ contentType: 'application/x-ndjson', body: events.map(JSON.stringify).join('\n') });
}

async function startDefaultDebate(page) {
  await page.getByLabel('Question or proposition').fill('Should transit be free?');
  await page.getByRole('spinbutton', { name: 'Rounds', exact: true }).fill('1');
  await page.getByRole('button', { name: 'Start Debate', exact: true }).click();
  await expect(page).toHaveURL(url => url.pathname === roomPath);
}

async function installStream(page) {
  await page.evaluate(() => {
    const originalFetch = window.fetch;
    window.enhancedRequestCount = 0;
    window.enhancedAborted = false;
    window.fetch = (url, options) => {
      if (!String(url).endsWith('/debate')) return originalFetch(url, options);
      window.enhancedRequestCount++;
      return Promise.resolve(new Response(new ReadableStream({
        start(controller) {
          window.enhancedStream = controller;
          options.signal.addEventListener('abort', () => {
            window.enhancedAborted = true;
            controller.error(new DOMException('Aborted', 'AbortError'));
          }, { once: true });
        },
      })));
    };
  });
}

async function sendEvents(page, events, close = false) {
  await page.evaluate(({ events, close }) => {
    window.enhancedStream.enqueue(new TextEncoder().encode(events.map(JSON.stringify).join('\n') + '\n'));
    if (close) window.enhancedStream.close();
  }, { events, close });
}

test.beforeEach(() => {
  test.skip(Boolean(process.env.FRONTEND_URL), 'Local mocked enhanced workflow only.');
});

test('configuration starts one request and local analysis preserves all settings, text and usage', async ({ page }) => {
  let requests = 0;
  await page.route('**/debate', route => {
    requests++;
    expect(route.request().postDataJSON()).toEqual({
      question: 'Should transit be free?',
      rounds: 1,
      agent_a_model: 'claude-haiku-5-5',
      agent_b_model: 'gemini/gemini-3.5-flash-lite',
      judge_model: 'gpt-6-sol',
      argument_word_limit: 500,
      first_speaker: 'Agent B',
      custom_agent_a_prompt: 'Support this',
      custom_agent_b_prompt: 'Oppose this',
      custom_judge_prompt: 'Judge this',
    });
    return fulfillEvents(route, [...completedMessages, { type: 'done' }]);
  });
  await page.goto('/');
  const navigation = page.getByRole('navigation', { name: 'Main navigation' });
  await expect(navigation.getByRole('link', { name: 'Services', exact: true })).toHaveCount(0);
  await expect(navigation.getByRole('link', { name: 'Debate', exact: true })).toBeVisible();
  await expect(navigation.getByRole('link', { name: 'Enhanced Debate Room', exact: true })).toHaveCount(0);
  await navigation.getByRole('link', { name: 'Debate', exact: true }).click();
  const setupHeader = page.locator('.debate-room > header');
  await expect(setupHeader.getByRole('heading', { name: 'Debate Configuration' })).toBeVisible();
  await expect(setupHeader.locator('p')).toHaveText('Two agents argue opposite sides of your question. See who wins.');
  await expect(page.getByRole('navigation', { name: 'Enhanced debate steps' })).toHaveCount(0);
  await expect(page.getByText('A three-step debate workflow', { exact: true })).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Start Debate', exact: true })).toBeDisabled();
  await page.getByLabel('Word Limit').fill('500');
  for (const [label, option] of [
    ['First Speaker', 'Agent B'],
    ['Agent A Model', 'Claude Haiku 5.5 (Anthropic)'],
    ['Agent B Model', 'Gemini 3.5 Flash-Lite (Google)'],
    ['Judge Model', 'GPT-6 Sol (OpenAI)'],
  ]) {
    await page.getByRole('combobox', { name: label }).click();
    await page.getByRole('option', { name: option, exact: true }).click();
  }
  const promptToggle = page.locator('summary').filter({ hasText: /^Custom prompts$/ });
  const agentPrompt = page.getByLabel('Agent A Prompt');
  await expect(agentPrompt).toBeHidden();
  await promptToggle.focus();
  await page.keyboard.press('Enter');
  await agentPrompt.fill(' Support this ');
  await page.getByLabel('Agent B Prompt').fill(' Oppose this ');
  await page.getByLabel('Judge Prompt').fill(' Judge this ');
  await promptToggle.click();
  await expect(agentPrompt).toBeHidden();
  await startDefaultDebate(page);
  await expect(page.getByRole('status')).toHaveText('Debate complete.');
  await expect(page.getByRole('article', { name: 'Active debate configuration' })).toContainText('First speaker: Agent B');
  await expect(page.locator('.transcript article')).toHaveCount(3);
  await page.getByRole('link', { name: 'Analyze the Debate', exact: true }).click();
  await expect(page).toHaveURL(url => url.pathname === analysisPath);
  await expect(page.getByRole('heading', { name: 'Debate Analysis', exact: true })).toBeVisible();
  const summary = page.getByRole('region', { name: 'Debate summary' });
  await expect(summary.locator('.page-metric-value')).toHaveText(['3', '11', '78', 'Tie', '10 → 30']);
  await expect(summary.getByRole('article', { name: 'Verdict' })).not.toContainText('Winning model:');
  await expect(summary.getByRole('article', { name: 'Matchup' })).toContainText('Agent A: Claude Haiku 5.5 (Anthropic)');
  await expect(summary.getByRole('article', { name: 'Matchup' })).toContainText('Agent B: Gemini 3.5 Flash-Lite (Google)');
  await expect(summary.getByRole('article', { name: 'Matchup' })).toContainText('Judge: GPT-6 Sol (OpenAI)');
  await expect(summary.getByRole('article', { name: 'Tokens by role' })).toContainText('Agent A: Prompt 20 · Completion 6');
  await expect(summary.getByRole('article', { name: 'Tokens by role' })).toContainText('Agent B: Prompt 10 · Completion 4');
  await expect(summary.getByRole('article', { name: 'Tokens by role' })).toContainText('Judge: Prompt 30 · Completion 8');
  await expect(summary.getByRole('article', { name: 'Context growth' })).toContainText('+20 tokens');
  await expect(page.locator('.response-metrics').first()).toContainText('Words: 3');
  await expect(page.locator('.response-metrics').first()).toContainText('Total tokens: 14');
  await expect(page.locator('.response-metrics').last()).toContainText('Words: 5');
  await expect(page.locator('.transcript .contribution').last()).toHaveText('Verdict: Tie\nMore evidence needed.');
  await expect(page.getByText('Token totals reported for 3 of 3 responses.', { exact: false })).toBeVisible();
  await page.getByRole('link', { name: 'Back to Debate Room', exact: true }).click();
  await page.getByRole('link', { name: 'Analyze the Debate', exact: true }).click();
  expect(requests).toBe(1);
});

test('analysis shows the winning model and same-model matchup flag', async ({ page }) => {
  const winningMessages = completedMessages.map(message => ({
    ...message,
    model: 'gpt-6-luna',
  }));
  winningMessages[2] = { ...winningMessages[2], content: 'Verdict: AgentB\nThe strongest argument.' };
  await page.route('**/debate', route => fulfillEvents(route, [...winningMessages, { type: 'done' }]));
  await page.goto(configurationPath);
  await startDefaultDebate(page);
  await page.getByRole('link', { name: 'Analyze the Debate', exact: true }).click();
  const summary = page.getByRole('region', { name: 'Debate summary' });
  await expect(summary.getByRole('article', { name: 'Verdict' })).toContainText('Agent B');
  await expect(summary.getByRole('article', { name: 'Verdict' })).toContainText('Winning model: GPT-6 Luna (OpenAI)');
  await expect(summary.getByRole('article', { name: 'Matchup' })).toContainText('All three roles use the same model.');
});

test('analysis stays gated through streaming and step navigation never restarts the request', async ({ page }) => {
  await page.goto(configurationPath);
  await installStream(page);
  await startDefaultDebate(page);
  const tracker = page.getByRole('region', { name: 'Debate progress', exact: true });
  await expect(tracker).toContainText('Agents are still working');
  await expect(tracker).toContainText('0 of 3 responses complete');
  await expect(tracker).toContainText('Up next: Round 1 of 1 · Agent A is preparing a response');
  await sendEvents(page, [completedMessages[0], { type: 'waiting', message: 'Retrying shortly.' }]);
  await expect(page.getByText('Against.\nSecond point.', { exact: true })).toBeVisible();
  await expect(page.getByRole('status')).toHaveText('Retrying shortly.');
  await expect(tracker).toContainText('1 of 3 responses complete');
  await expect(tracker).toContainText('Up next: Round 1 of 1 · Agent B is preparing a response');
  expect(await tracker.evaluate(el => el.previousElementSibling?.classList.contains('transcript'))).toBe(true);
  await expect(page.getByRole('link', { name: 'Analyze the Debate', exact: true })).toHaveCount(0);
  const steps = page.getByRole('navigation', { name: 'Enhanced debate steps' });
  await expect(steps.getByText('Analysis', { exact: true })).toHaveAttribute('aria-disabled', 'true');
  await steps.getByRole('link', { name: 'Configuration', exact: true }).click();
  await expect(page.getByLabel('Question or proposition')).toBeDisabled();
  await expect(page.getByRole('button', { name: 'Debating…' })).toBeDisabled();
  await steps.getByRole('link', { name: 'Debate Room', exact: true }).click();
  await page.evaluate(path => {
    window.history.pushState({}, '', path);
    window.dispatchEvent(new PopStateEvent('popstate'));
  }, analysisPath);
  await expect(page).toHaveURL(url => url.pathname === roomPath);
  await sendEvents(page, completedMessages.slice(1, 2));
  await expect(tracker).toContainText('Up next: The judge is preparing the verdict');
  await sendEvents(page, completedMessages.slice(2));
  await expect(page.locator('.transcript article')).toHaveCount(3);
  await expect(page.getByRole('link', { name: 'Analyze the Debate', exact: true })).toHaveCount(0);
  await expect(tracker).toContainText('Up next: Finalizing and saving the debate');
  await sendEvents(page, [{ type: 'done' }], true);
  await expect(page.getByRole('link', { name: 'Analyze the Debate', exact: true })).toBeVisible();
  await expect(tracker).toHaveCount(0);
  expect(await page.evaluate(() => window.enhancedRequestCount)).toBe(1);
});

test('analysis opens at the top instead of keeping the debate room scroll position', async ({ page }) => {
  await page.route('**/debate', route => fulfillEvents(route, [...completedMessages, { type: 'done' }]));
  await page.setViewportSize({ width: 1280, height: 480 });
  await page.goto(configurationPath);
  await startDefaultDebate(page);
  const analyze = page.getByRole('link', { name: 'Analyze the Debate', exact: true });
  await analyze.scrollIntoViewIfNeeded();
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(0);
  await analyze.click();
  await expect(page.getByRole('heading', { name: 'Debate Analysis', exact: true })).toBeVisible();
  // Read immediately so a smooth scroll still in progress would fail.
  expect(await page.evaluate(() => window.scrollY)).toBe(0);
});

test('missing token totals remain unavailable while reported zeros are retained', async ({ page }) => {
  let requests = 0;
  await page.route('**/debate', route => {
    requests++;
    const messages = requests === 1
      ? completedMessages.map((message, index) => index === 1 ? { ...message, usage: { prompt_tokens: 20 } } : message)
      : completedMessages.map(message => ({ ...message, usage: { prompt_tokens: 0, completion_tokens: 0, total_tokens: 0 } }));
    return fulfillEvents(route, [...messages, { type: 'done' }]);
  });
  await page.goto(configurationPath);
  await startDefaultDebate(page);
  await page.getByRole('link', { name: 'Analyze the Debate', exact: true }).click();
  const values = page.getByRole('region', { name: 'Debate summary' }).locator('.page-metric-value');
  await expect(values).toHaveText(['3', '11', 'Not available', 'Tie', '10 → 30']);
  await expect(page.getByRole('article', { name: 'Tokens by role' })).toContainText('Agent A: Prompt 20 · Completion Not available');
  await expect(page.getByText('Token totals reported for 2 of 3 responses.', { exact: false })).toBeVisible();
  await expect(page.locator('.response-metrics').nth(1)).toContainText('Prompt tokens: 20');
  await expect(page.locator('.response-metrics').nth(1)).toContainText('Total tokens: Not reported');
  await page.getByRole('link', { name: 'Configure Another Debate', exact: true }).click();
  await page.getByRole('button', { name: 'Start Debate', exact: true }).click();
  await page.getByRole('link', { name: 'Analyze the Debate', exact: true }).click();
  await expect(values).toHaveText(['3', '11', '0', 'Tie', '0 → 0']);
  expect(requests).toBe(2);
});

test('a failed run preserves partial responses, blocks analysis, and can be replaced by a new run', async ({ page }) => {
  let requests = 0;
  await page.route('**/debate', route => {
    requests++;
    return fulfillEvents(route, requests === 1
      ? [{ ...completedMessages[0], content: 'Previous partial contribution.' }, { type: 'error', message: 'Provider quota reached.' }]
      : [...completedMessages, { type: 'done' }]);
  });
  await page.goto(configurationPath);
  await startDefaultDebate(page);
  await expect(page.getByRole('alert')).toHaveText('Provider quota reached.');
  await expect(page.getByText('Previous partial contribution.', { exact: true })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Analyze the Debate', exact: true })).toHaveCount(0);
  await page.getByRole('link', { name: 'Back to Configuration', exact: true }).click();
  await expect(page.getByLabel('Question or proposition')).toHaveValue('Should transit be free?');
  await page.getByRole('button', { name: 'Start Debate', exact: true }).click();
  await expect(page.getByRole('status')).toHaveText('Debate complete.');
  await expect(page.getByText('Previous partial contribution.', { exact: true })).toHaveCount(0);
  await expect(page.getByRole('alert')).toHaveCount(0);
  await expect(page.getByRole('link', { name: 'Analyze the Debate', exact: true })).toBeVisible();
  expect(requests).toBe(2);
});

test('a done event without a judge verdict does not unlock analysis', async ({ page }) => {
  await page.route('**/debate', route => fulfillEvents(route, [completedMessages[0], { type: 'done' }]));
  await page.goto(configurationPath);
  await startDefaultDebate(page);
  await expect(page.getByRole('alert')).toContainText("ended without a judge's verdict");
  await expect(page.getByRole('link', { name: 'Analyze the Debate', exact: true })).toHaveCount(0);
});

test('save banner shows success, failure, or nothing depending on the saved event', async ({ page }) => {
  for (const [saved, text] of [
    [{ type: 'saved', ok: true }, 'Nice, your debate was saved.'],
    [{ type: 'saved', ok: false }, 'Oops, something went wrong - this run was not saved.'],
    [null, null],
  ]) {
    await page.unroute('**/debate').catch(() => {});
    await page.route('**/debate', route => fulfillEvents(route, [...completedMessages, ...(saved ? [saved] : []), { type: 'done' }]));
    await page.goto(configurationPath);
    await startDefaultDebate(page);
    await expect(page.getByText('Debate complete.')).toBeVisible();
    if (text) await expect(page.locator('.save-banner')).toContainText(text);
    else await expect(page.locator('.save-banner')).toHaveCount(0);
  }
});

test('invalid usage is reported rather than displayed as a fabricated metric', async ({ page }) => {
  await page.route('**/debate', route => fulfillEvents(route, [
    { ...completedMessages[0], usage: { total_tokens: -1 } }, { type: 'done' },
  ]));
  await page.goto(configurationPath);
  await startDefaultDebate(page);
  await expect(page.getByRole('alert')).toHaveText('The backend returned invalid token usage.');
  await expect(page.getByRole('link', { name: 'Analyze the Debate', exact: true })).toHaveCount(0);
});

test('leaving the workflow cancels its stream and returning starts with a blank configuration', async ({ page }) => {
  await page.goto(configurationPath);
  await installStream(page);
  await startDefaultDebate(page);
  await sendEvents(page, [completedMessages[0]]);
  await page.getByRole('navigation', { name: 'Main navigation' }).getByRole('link', { name: '50/50', exact: true }).click();
  await expect.poll(() => page.evaluate(() => window.enhancedAborted)).toBe(true);
  await page.getByRole('navigation', { name: 'Main navigation' }).getByRole('link', { name: 'Debate', exact: true }).click();
  await expect(page.getByLabel('Question or proposition')).toBeEmpty();
  await expect(page.getByRole('button', { name: 'Start Debate', exact: true })).toBeDisabled();
  await expect(page.getByText('Against.\nSecond point.', { exact: true })).toHaveCount(0);
  expect(await page.evaluate(() => window.enhancedRequestCount)).toBe(1);
});

test('refresh resets analysis and all three steps fit a mobile screen', async ({ page }) => {
  let requests = 0;
  await page.route('**/debate', route => {
    requests++;
    return fulfillEvents(route, [...completedMessages, { type: 'done' }]);
  });
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto(configurationPath);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
  await startDefaultDebate(page);
  await expect(page.getByRole('link', { name: 'Analyze the Debate', exact: true })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
  await page.getByRole('link', { name: 'Analyze the Debate', exact: true }).click();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
  await page.reload();
  await expect(page).toHaveURL(url => url.pathname === configurationPath);
  await expect(page.getByLabel('Question or proposition')).toBeEmpty();
  expect(requests).toBe(1);
});

test('direct and legacy links enter configuration without starting a debate', async ({ page }) => {
  let requests = 0;
  await page.route('**/debate', route => { requests++; return route.abort(); });
  for (const path of [roomPath, analysisPath, '/enhanced-debate', '/enhanced-debate/unknown']) {
    await page.goto(path);
    await expect(page).toHaveURL(url => url.pathname === configurationPath);
    await expect(page.getByRole('heading', { name: 'Debate Configuration', exact: true })).toBeVisible();
  }
  for (const path of ['/services', '/en/services', '/es/services']) {
    await page.goto(`${path}?source=bookmark#configuration`);
    await expect(page).toHaveURL(url =>
      url.pathname === configurationPath && url.search === '?source=bookmark' && url.hash === '#configuration');
  }
  await page.getByLabel('Question or proposition').fill('A question');
  for (const rounds of ['0', '21', '1.5', '']) {
    await page.getByRole('spinbutton', { name: 'Rounds', exact: true }).fill(rounds);
    await page.getByRole('button', { name: 'Start Debate', exact: true }).click();
    await expect(page).toHaveURL(url => url.pathname === configurationPath);
  }
  expect(requests).toBe(0);
});
