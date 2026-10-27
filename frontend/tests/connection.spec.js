import { test, expect } from '@playwright/test';

test('app loads and backend health is reachable', async ({ page }) => {
  if (!process.env.FRONTEND_URL) {
    await page.route('**/health', route => route.fulfill({ json: { status: 'ok' } }));
  }
  await page.goto('/debate-room');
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
      custom_agent_a_prompt: expect.stringContaining('affirmative advocate'),
      custom_agent_b_prompt: expect.stringContaining('opposing advocate'),
      custom_judge_prompt: expect.stringContaining('impartial judge'),
    });
    const messages = [];
    for (let round = 1; round <= 2; round++) {
      for (const speaker of ['Agent A', 'Agent B']) {
        messages.push({ type: 'message', round, speaker, model: 'gpt-6-luna', content: `${speaker} argument ${round}` });
      }
    }
    messages.push({ type: 'message', speaker: 'Judge', content: 'Verdict: Tie\nBoth sides made useful points.' }, { type: 'done' });
    await route.fulfill({ contentType: 'application/x-ndjson', body: messages.map(JSON.stringify).join('\n') + '\n' });
  });
  await page.goto('/debate-room');
  await expect(page.getByRole('button', { name: 'Start debate' })).toBeDisabled();
  await page.getByLabel('Question or proposition').fill('Should transit be free?');
  await page.getByLabel('Rounds').fill('2');
  await page.getByRole('button', { name: 'Start debate' }).click();
  await expect(page.getByRole('status')).toHaveText('Debate complete.');
  await expect(page.locator('article')).toHaveCount(5);
  await expect(page.locator('.transcript').getByText('Verdict: Tie', { exact: false })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Start debate' })).toBeEnabled();
});

test('failed later turn preserves completed contributions', async ({ page }) => {
  test.skip(Boolean(process.env.FRONTEND_URL), 'Local mocked debate only.');
  await page.route('**/debate', route => route.fulfill({
    contentType: 'application/x-ndjson',
    body: JSON.stringify({ type: 'message', speaker: 'Agent A', round: 1, content: 'Completed argument.' }) + '\n'
      + JSON.stringify({ type: 'error', message: 'OpenAI usage limit reached.' }) + '\n',
  }));
  await page.goto('/debate-room');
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
  await page.goto('/debate-room');
  await page.getByLabel('Question or proposition').fill('Should transit be free?');
  await page.getByRole('button', { name: 'Start debate' }).click();
  await expect(page.getByRole('alert')).toContainText('backend/.env');
});

test('all debate settings reach the API and provider badges survive migration', async ({ page }) => {
  test.skip(Boolean(process.env.FRONTEND_URL), 'Local mocked debate only.');
  await page.route('**/debate', route => {
    expect(route.request().postDataJSON()).toEqual({
      question: 'A custom proposition',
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
    return route.fulfill({
      contentType: 'application/x-ndjson',
      body: [
        { type: 'status', speaker: 'Agent B', round: 1 },
        { type: 'waiting', message: 'Retrying shortly.' },
        { type: 'message', speaker: 'Agent B', round: 1, model: 'gemini/gemini-3.5-flash-lite', content: 'Against.\nA second line.' },
        { type: 'message', speaker: 'Agent A', round: 1, model: 'claude-haiku-5-5', content: 'For.' },
        { type: 'message', speaker: 'Judge', round: null, model: 'gpt-6-sol', content: 'Verdict: Tie' },
        { type: 'done' },
      ].map(JSON.stringify).join('\n'),
    });
  });
  await page.goto('/debate-room');
  await page.getByLabel('Question or proposition').fill('  A custom proposition  ');
  await page.getByRole('spinbutton', { name: 'Rounds', exact: true }).fill('1');
  await page.getByRole('spinbutton', { name: 'Word Limit', exact: true }).fill('500');
  for (const [label, option] of [
    ['First Speaker', 'Agent B'],
    ['Agent A Model', 'Claude Haiku 5.5 (Anthropic)'],
    ['Agent B Model', 'Gemini 3.5 Flash-Lite (Google)'],
    ['Judge Model', 'GPT-6 Sol (OpenAI)'],
  ]) {
    await page.getByRole('combobox', { name: label }).click();
    await page.getByRole('option', { name: option, exact: true }).click();
  }
  await page.getByLabel('Agent A Prompt').fill(' Support this ');
  await page.getByLabel('Agent B Prompt').fill(' Oppose this ');
  await page.getByLabel('Judge Prompt').fill(' Judge this ');
  await page.getByRole('button', { name: 'Start debate' }).click();
  await expect(page.getByRole('status')).toHaveText('Debate complete.');
  const transcript = page.getByRole('region', { name: 'Debate transcript' });
  await expect(transcript.locator('article')).toHaveCount(3);
  await expect(transcript.locator('article').first()).toContainText('Round 1 · Agent B');
  await expect(transcript.getByText('Claude Haiku 5.5 (Anthropic)', { exact: true })).toBeVisible();
  await expect(transcript.locator('svg')).toHaveCount(3);
  await expect(transcript.locator('.contribution').first()).toHaveText('Against.\nA second line.');
});

test('English SPA navigation, direct links and refreshes work', async ({ page }) => {
  await page.goto('/');
  await expect(page).toHaveURL(/\/$/);
  await page.evaluate(() => { window.spaNavigationMarker = 'preserved'; });
  const nav = page.getByRole('navigation', { name: 'Main navigation' });
  await nav.getByRole('link', { name: 'Debate Room Demo', exact: true }).click();
  await expect(page).toHaveURL(/\/debate-room$/);
  await expect(page.getByLabel('Question or proposition')).toBeVisible();
  expect(await page.evaluate(() => window.spaNavigationMarker)).toBe('preserved');
  await page.reload();
  await expect(page.getByRole('heading', { name: 'Debate Room', exact: true })).toBeVisible();

  await expect(page.locator('html')).toHaveAttribute('lang', 'en');
  await expect(page.locator('#language-switcher')).toHaveCount(0);
  await page.locator('footer').getByRole('link', { name: 'About Us', exact: true }).click();
  await expect(page).toHaveURL(/\/about$/);
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
  await page.goBack();
  await expect(page.getByLabel('Question or proposition')).toBeVisible();
});

test('every scaffold route renders and Contact explicitly disables submission', async ({ page }) => {
  for (const path of ['', '/about', '/enhanced-debate/configuration', '/debate-archive', '/findings', '/faq', '/contact']) {
    await page.goto(path || '/');
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
  }
  await expect(page.getByRole('alert')).toContainText('disabled until Firebase is configured');
  await expect(page.getByRole('button', { name: 'Send Message' })).toBeDisabled();
  await expect(page.locator('input[name="email"]')).toBeDisabled();
});

test('incomplete streams preserve responses and let the user retry', async ({ page }) => {
  test.skip(Boolean(process.env.FRONTEND_URL), 'Local mocked debate only.');
  await page.route('**/debate', route => route.fulfill({
    contentType: 'application/x-ndjson',
    body: JSON.stringify({ type: 'message', speaker: 'Agent A', round: 1, content: 'Partial result.' }),
  }));
  await page.goto('/debate-room');
  await page.getByLabel('Question or proposition').fill('A question');
  await page.getByRole('button', { name: 'Start debate' }).click();
  await expect(page.getByRole('alert')).toContainText('connection ended before the debate finished');
  await expect(page.getByText('Partial result.', { exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Start debate' })).toBeEnabled();
});

test('leaving a running debate aborts the request and a new visit starts clean', async ({ page }) => {
  test.skip(Boolean(process.env.FRONTEND_URL), 'Local mocked debate only.');
  await page.goto('/debate-room');
  await page.evaluate(() => {
    const originalFetch = window.fetch;
    window.debateAborted = false;
    window.fetch = (url, options) => {
      if (!String(url).endsWith('/debate')) return originalFetch(url, options);
      return new Promise((_resolve, reject) => {
        options.signal.addEventListener('abort', () => {
          window.debateAborted = true;
          reject(new DOMException('Aborted', 'AbortError'));
        }, { once: true });
      });
    };
  });
  await page.getByLabel('Question or proposition').fill('A question');
  await page.getByRole('button', { name: 'Start debate' }).click();
  await expect(page.getByRole('button', { name: 'Debating…' })).toBeDisabled();
  await expect(page.getByLabel('Question or proposition')).toBeDisabled();
  await page.getByRole('navigation', { name: 'Main navigation' }).getByRole('link', { name: 'Home', exact: true }).click();
  await expect.poll(() => page.evaluate(() => window.debateAborted)).toBe(true);
  await page.goBack();
  await expect(page.getByLabel('Question or proposition')).toBeEmpty();
  await expect(page.getByRole('status')).toHaveText('Enter a question to begin.');
});

test('debate form and navigation fit a narrow screen', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto('/debate-room');
  await expect(page.getByLabel('Question or proposition')).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
  await page.getByRole('button', { name: 'Toggle navigation' }).click();
  await expect(page.getByRole('navigation', { name: 'Main navigation' }).getByRole('link', { name: 'Debate Room Demo', exact: true })).toBeVisible();
});

test('streamed status and split UTF-8 responses render before completion', async ({ page }) => {
  test.skip(Boolean(process.env.FRONTEND_URL), 'Local mocked debate only.');
  await page.goto('/debate-room');
  await page.evaluate(() => {
    const originalFetch = window.fetch;
    window.fetch = (url, options) => {
      if (!String(url).endsWith('/debate')) return originalFetch(url, options);
      const stream = new ReadableStream({
        start(controller) {
          window.debateStreamController = controller;
          options.signal.addEventListener('abort', () => controller.error(new DOMException('Aborted', 'AbortError')));
        },
      });
      return Promise.resolve(new Response(stream));
    };
  });
  await page.getByLabel('Question or proposition').fill('A question');
  await page.getByRole('button', { name: 'Start debate' }).click();
  await page.evaluate(() => {
    window.debateStreamController.enqueue(new TextEncoder().encode(
      JSON.stringify({ type: 'status', speaker: 'Agent A', round: 1 }) + '\n'));
  });
  await expect(page.getByRole('status')).toHaveText('Round 1 of 3: Agent A responding…');
  await page.evaluate(() => {
    const encoder = new TextEncoder();
    const bytes = encoder.encode(JSON.stringify({ type: 'message', speaker: 'Agent A', round: 1, content: 'Café argument.' }) + '\n');
    const split = bytes.indexOf(0xc3) + 1;
    window.debateStreamController.enqueue(bytes.slice(0, split));
    window.remainingMessageBytes = bytes.slice(split);
  });
  await expect(page.locator('.transcript article')).toHaveCount(0);
  await page.evaluate(() => {
    window.debateStreamController.enqueue(window.remainingMessageBytes);
    window.debateStreamController.enqueue(new TextEncoder().encode(
      JSON.stringify({ type: 'waiting', message: 'Retrying shortly.' }) + '\n'));
  });
  await expect(page.getByText('Café argument.', { exact: true })).toBeVisible();
  await expect(page.getByRole('status')).toHaveText('Retrying shortly.');
  await expect(page.getByRole('button', { name: 'Debating…' })).toBeDisabled();
  await page.evaluate(() => {
    window.debateStreamController.enqueue(new TextEncoder().encode('{"type":"done"}'));
    window.debateStreamController.close();
  });
  await expect(page.getByRole('status')).toHaveText('Debate complete.');
  await expect(page.getByRole('button', { name: 'Start debate' })).toBeEnabled();
});

test('debate links stay unprefixed and unknown routes redirect to Home', async ({ page }) => {
  await page.goto('/debate-room');
  await expect(page).toHaveURL(/\/debate-room$/);
  await expect(page.getByRole('heading', { name: 'Debate Room', exact: true })).toBeVisible();
  await page.goto('/nonexistent');
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
});

test('Portfolio is removed from navigation and old URLs fall back to Home', async ({ page }) => {
  for (const path of ['/', '/portfolio', '/en/portfolio', '/es/portfolio']) {
    await page.goto(path);
    await expect(page).toHaveURL(url => url.pathname === '/');
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Business Brochure Template');
    await expect(page.getByRole('navigation', { name: 'Main navigation' }).getByRole('link', { name: 'Portfolio', exact: true })).toHaveCount(0);
    await expect(page.locator('a[href="/portfolio"]')).toHaveCount(0);
  }
});

test('all pages share the debate typography, panels and responsive layout', async ({ page }) => {
  const paths = ['', '/about', '/contact', '/faq', '/enhanced-debate/configuration', '/findings'];
  for (const width of [1280, 375]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto('/debate-room');
    const getPageStyles = () => page.locator('.app-page').evaluate(element => {
      const style = getComputedStyle(element);
      const heading = getComputedStyle(element.querySelector('h1'));
      return {
        width: element.getBoundingClientRect().width,
        maxWidth: style.maxWidth,
        padding: style.paddingInlineStart,
        marginTop: style.marginTop,
        font: style.fontFamily,
        color: style.color,
        headingSize: heading.fontSize,
        headingAlign: heading.textAlign,
      };
    });
    const debateStyles = await getPageStyles();
    expect(debateStyles.maxWidth).toBe('760px');
    expect(debateStyles.headingSize).toBe('32px');
    expect(debateStyles.padding).toBe(width === 375 ? '16px' : '24px');
    for (const path of paths) {
      await page.goto(path || '/');
      await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
      expect(await getPageStyles()).toEqual(debateStyles);
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
      await expect(page.locator('main .container, main .row, main .card, main .btn')).toHaveCount(0);
      const panel = page.locator('.app-page article, .app-page details').first();
      await expect(panel).toHaveCSS('border-radius', '8px');
      await expect(panel).toHaveCSS('border-top-width', '1px');
      await expect(panel).toHaveCSS('box-shadow', 'none');
      if (!['/about', '/contact'].includes(path)) {
        await expect(page.locator('.page-button, button[type="submit"]').first()).toHaveCSS('background-color', 'rgb(38, 62, 100)');
        await expect(page.locator('.page-button, button[type="submit"]').first()).toHaveCSS('border-radius', '6px');
      }
    }
  }
});

test('restyled FAQ preserves keyboard expansion and one open answer per category', async ({ page }) => {
  await page.goto('/faq');
  const firstCategory = page.locator('.page-section').first();
  const first = firstCategory.locator('details').nth(0);
  const second = firstCategory.locator('details').nth(1);
  await expect(first).not.toHaveAttribute('open');
  await first.locator('summary').focus();
  await page.keyboard.press('Enter');
  await expect(first).toHaveAttribute('open', '');
  await expect(first.locator('p')).toBeVisible();
  await second.locator('summary').click();
  await expect(second).toHaveAttribute('open', '');
  await expect(first).not.toHaveAttribute('open');
  const otherCategory = page.locator('.page-section').nth(1).locator('details').first();
  await otherCategory.locator('summary').click();
  await expect(otherCategory).toHaveAttribute('open', '');
  await expect(second).toHaveAttribute('open', '');
  await otherCategory.locator('summary').focus();
  await page.keyboard.press('Enter');
  await expect(otherCategory).not.toHaveAttribute('open');
  await page.locator('main').getByRole('link', { name: 'Contact Us', exact: true }).click();
  await expect(page).toHaveURL(/\/contact$/);
  await expect(page.getByLabel('Email *', { exact: true })).toBeDisabled();
});

test('Bootstrap shell retains its custom palette, font and responsive navigation', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto('/');
  await expect(page.locator('body')).toHaveCSS('font-family', 'sans-serif');
  await expect(page.getByRole('navigation', { name: 'Main navigation' })).toHaveCSS('background-color', 'rgb(52, 58, 64)');
  await expect(page.locator('footer')).toHaveCSS('background-color', 'rgb(52, 58, 64)');
  await expect(page.locator('footer')).toHaveCSS('color', 'rgb(248, 249, 250)');
  await expect(page.getByRole('main')).toHaveCSS('flex-grow', '1');
  await expect(page.locator('#language-switcher')).toHaveCount(0);
  await expect(page.getByRole('navigation', { name: 'Main navigation' }).locator('.dropdown')).toHaveCount(0);

  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto('/');
  const nav = page.getByRole('navigation', { name: 'Main navigation' });
  await expect(nav.getByRole('link', { name: 'Debate Room Demo', exact: true })).not.toBeVisible();
  await page.getByRole('button', { name: 'Toggle navigation' }).click();
  await nav.getByRole('link', { name: 'Debate Room Demo', exact: true }).click();
  await expect(page).toHaveURL(/\/debate-room$/);
});

test('legacy language bookmarks redirect to English and preserve query strings and hashes', async ({ page }) => {
  const paths = ['', '/debate-room', '/about', '/enhanced-debate/configuration', '/findings', '/faq', '/contact'];
  for (const prefix of ['en', 'es']) {
    for (const path of paths) {
      await page.goto(`/${prefix}${path}?source=bookmark#content`);
      await expect(page).toHaveURL(url =>
        url.pathname === (path || '/') && url.search === '?source=bookmark' && url.hash === '#content');
      await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
      await expect(page.locator('html')).toHaveAttribute('lang', 'en');
    }
  }
  await page.goto('/es/nonexistent');
  await expect(page).toHaveURL(/\/$/);
});

test.describe('English-only content', () => {
  test.use({ locale: 'es-ES' });

  test('browser language never changes the content or links', async ({ page }) => {
    for (const path of ['/', '/about', '/enhanced-debate/configuration', '/findings', '/faq', '/contact', '/debate-room']) {
      await page.goto(path);
      await expect(page).toHaveURL(url => url.pathname === path);
      await expect(page.locator('html')).toHaveAttribute('lang', 'en');
      await expect(page.locator('html')).toHaveAttribute('dir', 'ltr');
      await expect(page.locator('html')).not.toHaveAttribute('data-locale');
      await expect(page.getByRole('navigation', { name: 'Main navigation' }).getByRole('link', { name: 'Home', exact: true })).toBeVisible();
      await expect(page.locator('#language-switcher')).toHaveCount(0);
      await expect(page.locator('a[href="/en"], a[href="/es"], a[href^="/en/"], a[href^="/es/"]')).toHaveCount(0);
    }
    await page.goto('/es/about');
    await expect(page).toHaveURL(url => url.pathname === '/about');
    await expect(page.getByRole('heading', { name: 'About Us', exact: true })).toBeVisible();
    await page.getByRole('navigation', { name: 'Main navigation' }).getByRole('link', { name: 'Contact', exact: true }).click();
    await expect(page).toHaveURL(url => url.pathname === '/contact');
    await expect(page.getByRole('alert')).toContainText('Contact submission is disabled until Firebase is configured.');
  });

  test('Findings distinguishes placeholder metrics and hypotheses from measured research', async ({ page }) => {
    await page.goto('/');
    const nav = page.getByRole('navigation', { name: 'Main navigation' });
    await expect(nav.getByRole('link', { name: 'Testimonials', exact: true })).toHaveCount(0);
    await nav.getByRole('link', { name: 'Findings', exact: true }).click();
    await expect(page).toHaveURL(url => url.pathname === '/findings');
    await expect(page.getByRole('heading', { name: 'Findings', exact: true })).toBeVisible();
    await expect(page.locator('.page-notice')).toContainText('placeholders, not measured results');
    const metrics = page.getByRole('region', { name: 'Research metrics' });
    await expect(metrics.locator('h3')).toHaveText([
      'Evaluated debates', 'Accuracy change', 'Median latency', 'Mean token usage',
    ]);
    await expect(metrics.locator('.page-metric-value')).toHaveText([
      'Not available', 'Not measured', 'Not measured', 'Not measured',
    ]);
    const hypotheses = page.getByRole('region', { name: 'Research hypotheses' });
    await expect(hypotheses.locator('article')).toHaveCount(3);
    await expect(hypotheses.getByText('Untested hypothesis', { exact: true })).toHaveCount(3);
    await expect(hypotheses.getByText('Evidence needed:', { exact: true })).toHaveCount(3);
    await expect(page.getByRole('region', { name: 'Before publishing measured findings' }))
      .toContainText("a judge's verdict alone is not evidence of factual correctness");
    await expect(page.getByRole('main')).not.toContainText('Client Satisfaction');
    await expect(page.getByRole('main')).toContainText('Interactive runs do not automatically populate these research metrics.');
    await page.reload();
    await expect(page.getByRole('heading', { name: 'Findings', exact: true })).toBeVisible();
    await page.getByRole('link', { name: 'Open Debate Room', exact: true }).click();
    await expect(page).toHaveURL(url => url.pathname === '/debate-room');
    await expect(page.getByLabel('Question or proposition')).toBeVisible();
  });

  test('old testimonial bookmarks redirect to Findings without losing URL state', async ({ page }) => {
    for (const path of ['/testimonials', '/testimonials/', '/en/testimonials', '/es/testimonials']) {
      await page.goto(`${path}?source=bookmark#findings-hypotheses`);
      await expect(page).toHaveURL(url =>
        url.pathname === '/findings' && url.search === '?source=bookmark' && url.hash === '#findings-hypotheses');
      await expect(page.getByRole('heading', { name: 'Findings', exact: true })).toBeVisible();
    }
  });
});
