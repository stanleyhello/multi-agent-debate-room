/*
File Name:   question-generator.spec.js
Feature:  Playwright tests for the 50-50 debate question generator component

Created On:   11/10/2026
Created By:  Thane Thompson
AI Use Citation:
Assistance Tool:  Github Copilot using GPT-6 Astra
Scope of Help:  Generate tests for page and component and service for the 50-50qs.tsx component.

Last Modified On: 11/12/2026
Last Modified By:  Thane Thompson
Assistance Tool:  Github Copilot Fusion
Scope of Help:  Revise Playwright tests for the 50-50 debate question generator component.
*/
import { test, expect } from '@playwright/test';
import { readFile } from 'node:fs/promises';

const endpoint = '**/api/components/questions/generate';
const fixture = () => ({
  question_set_id: '66f2414b-4fdd-426b-8c6e-4039e5485e91',
  generated_at: '2026-11-10T12:34:56Z',
  model: 'test-openai-model',
  questions: Array.from({ length: 50 }, (_, index) => ({
    id: index + 1,
    category: 'Education',
    question: `Candidate debate question ${index + 1}?`,
    position_a: `Position A ${index + 1}, with "quotes"\nand a second line.`,
    position_b: `Position B ${index + 1}.`,
    balance_rationale: `Rationale ${index + 1}: autonomy versus shared interests.`,
  })),
});

test.beforeEach(async ({ page }) => {
  test.skip(Boolean(process.env.FRONTEND_URL), 'Local mocked generation only.');
  await page.route('**/question-evaluations', route => route.fulfill({ json: [] }));
});

test('Components navigation, request, loading, 50 rows, expansion and regeneration', async ({ page }) => {
  let release;
  let calls = 0;
  let gate = new Promise(resolve => { release = resolve; });
  await page.route(endpoint, async route => {
    calls++;
    expect(route.request().postDataJSON()).toEqual({ count: 50, category: 'Education', prompt: 'Focus on teaching.' });
    expect(route.request().headers().authorization).toBeUndefined();
    expect(route.request().postData()).not.toMatch(/api_key/i);
    await gate;
    await route.fulfill({ json: fixture() });
  });
  await page.goto('/');
  await expect(page).toHaveURL(/\/enhanced-debate\/configuration$/);
  await page.getByRole('navigation', { name: 'Main navigation' }).getByRole('link', { name: '50/50 Test', exact: true }).click();
  await expect(page).toHaveURL(/\/components$/);
  await expect(page.getByRole('heading', { name: '50/50 Debate Question Generator' })).toBeVisible();
  await expect(page.getByText(/not empirically validated/)).toBeVisible();
  await page.getByLabel('Category', { exact: true }).selectOption('Education');
  await page.getByLabel('Generating prompt / researcher guidance').fill('Focus on teaching.');
  await page.getByRole('button', { name: 'Generate 50 Questions' }).click();
  await expect(page.getByRole('button', { name: 'Generate 50 Questions' })).toBeDisabled();
  await expect(page.locator('.question-generator').getByRole('status')).toContainText('Generating and validating');
  const generating = page.getByRole('progressbar', { name: 'Generating questions', exact: true });
  await expect(generating).toBeVisible();
  await expect(generating).not.toHaveAttribute('value');
  release();
  const questionList = page.locator('.question-list');
  const toggle = questionList.locator('summary');
  await expect(toggle).toHaveText('View Generated debate questions (50)');
  await expect(questionList).toHaveJSProperty('open', false);
  await expect(page.getByRole('table', { name: 'Generated debate questions' })).toHaveCount(0);
  await expect(generating).toHaveCount(0);
  await toggle.focus();
  await page.keyboard.press('Enter');
  await expect(page.locator('tbody tr:visible')).toHaveCount(50);
  await page.getByRole('button', { name: 'Expand question 2', exact: true }).click();
  const details = page.locator('tbody tr:visible').filter({ hasText: 'Rationale 2:' });
  await expect(details).toContainText('Position A 2, with "quotes"');
  await expect(details).toContainText('Position B 2.');
  await page.getByRole('button', { name: 'Collapse question 2', exact: true }).click();
  await expect(page.locator('tbody tr:visible')).toHaveCount(50);
  await toggle.click();
  await expect(questionList).toHaveJSProperty('open', false);
  await toggle.click();
  gate = new Promise(resolve => { release = resolve; });
  await page.getByRole('button', { name: 'Regenerate', exact: true }).click();
  await expect(page.getByRole('progressbar', { name: 'Regenerating questions', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Regenerate', exact: true })).toBeDisabled();
  await expect(page.locator('tbody tr:visible')).toHaveCount(50);
  release();
  await expect(page.getByRole('button', { name: 'Regenerate', exact: true })).toBeEnabled();
  await expect(page.getByRole('progressbar')).toHaveCount(0);
  await expect(questionList).toHaveJSProperty('open', false);
  await toggle.click();
  await expect(page.locator('tbody tr:visible')).toHaveCount(50);
  expect(calls).toBe(2);
  await page.reload();
  await expect(page.getByRole('heading', { name: '50/50 Debate Question Generator' })).toBeVisible();
  await expect(page.locator('table')).toHaveCount(0);
});

// Parse actual downloaded CSV, including quoted newlines and doubled quotation marks.
function parseCsv(text) {
  const rows = [];
  let row = [], value = '', quoted = false;
  text = text.replace(/^\uFEFF/, '');
  for (let i = 0; i < text.length; i++) {
    const char = text[i];
    if (char === '"') {
      if (quoted && text[i + 1] === '"') { value += '"'; i++; }
      else quoted = !quoted;
    } else if (char === ',' && !quoted) {
      row.push(value); value = '';
    } else if (char === '\r' && text[i + 1] === '\n' && !quoted) {
      row.push(value); rows.push(row); row = []; value = ''; i++;
    } else value += char;
  }
  expect(quoted).toBe(false);
  return rows;
}

test('CSV and JSON downloads preserve metadata and escape spreadsheet cells without new requests', async ({ page }) => {
  const data = fixture();
  const unsafe = ['=1+1', '+SUM(1,2)', '-1+2', '@SUM(1,2)', '\tformula', '\rformula', '\nformula', '  =1+1'];
  unsafe.forEach((value, i) => { data.questions[i].position_b = value; });
  data.questions[8].position_b = 'Caf\u00e9';
  let calls = 0;
  await page.route(endpoint, route => { calls++; return route.fulfill({ json: data }); });
  await page.goto('/components');
  await page.getByRole('button', { name: 'Generate 50 Questions' }).click();
  const jsonDownload = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Download JSON' }).click();
  const json = await jsonDownload;
  expect(json.suggestedFilename()).toBe('debate_questions_20261110_123456.json');
  expect(JSON.parse(await readFile(await json.path(), 'utf8'))).toEqual(data);
  const csvDownload = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Download CSV' }).click();
  const csv = await csvDownload;
  expect(csv.suggestedFilename()).toBe('debate_questions_20261110_123456.csv');
  const rows = parseCsv(await readFile(await csv.path(), 'utf8'));
  expect(rows).toHaveLength(51);
  expect(rows[0]).toEqual(['question_set_id', 'generated_at', 'model', 'id', 'category', 'question', 'position_a', 'position_b', 'balance_rationale']);
  for (const [index, question] of data.questions.entries()) {
    expect(rows[index + 1]).toEqual([
      data.question_set_id, data.generated_at, data.model, String(question.id),
      question.category, question.question, question.position_a,
      index < unsafe.length ? "'" + question.position_b : question.position_b, question.balance_rationale,
    ]);
  }
  expect(calls).toBe(1);
});

test('API errors and malformed regeneration preserve the previous successful set and allow retry', async ({ page }) => {
  await page.route(endpoint, route => route.fulfill({ json: fixture() }));
  await page.goto('/components');
  await page.getByRole('button', { name: 'Generate 50 Questions' }).click();
  await page.locator('.question-list > summary').click();
  await expect(page.locator('tbody tr:visible')).toHaveCount(50);
  for (const status of [429, 502, 503, 504]) {
    await page.route(endpoint, route => route.fulfill({ status, json: { detail: `Generation failed (${status}). Retry.` } }));
    await page.getByRole('button', { name: 'Regenerate', exact: true }).click();
    await expect(page.getByRole('alert')).toHaveText(`Generation failed (${status}). Retry.`);
    await expect(page.getByRole('progressbar')).toHaveCount(0);
    await expect(page.locator('tbody tr:visible')).toHaveCount(50);
  }
  const badSets = [
    { ...fixture(), questions: fixture().questions.slice(1) },
    { ...fixture(), generated_at: 'invalid' },
    { ...fixture(), questions: fixture().questions.map(q => ({ ...q, id: 1 })) },
    { ...fixture(), questions: fixture().questions.map(q => ({ ...q, question: 'Duplicate?' })) },
    { ...fixture(), questions: fixture().questions.map(q => ({ ...q, position_a: '' })) },
  ];
  for (const data of badSets) {
    await page.route(endpoint, route => route.fulfill({ json: data }));
    await page.getByRole('button', { name: 'Regenerate', exact: true }).click();
    await expect(page.getByRole('alert')).toContainText('invalid or incomplete');
    await expect(page.getByRole('progressbar')).toHaveCount(0);
    await expect(page.locator('tbody tr:visible')).toHaveCount(50);
  }
  await page.route(endpoint, route => route.abort());
  await page.getByRole('button', { name: 'Regenerate', exact: true }).click();
  await expect(page.getByRole('alert')).toContainText('Could not reach the backend');
  await page.route(endpoint, route => route.fulfill({ status: 502, contentType: 'text/html', body: '<h1>Bad gateway</h1>' }));
  await page.getByRole('button', { name: 'Regenerate', exact: true }).click();
  await expect(page.getByRole('alert')).toContainText('HTTP 502');
  await page.route(endpoint, route => route.fulfill({ json: fixture() }));
  await page.getByRole('button', { name: 'Regenerate', exact: true }).click();
  await expect(page.getByRole('alert')).toHaveCount(0);
});

test('original PIN login gates pages without requiring a session token', async ({ page }) => {
  await page.goto('/login');
  await page.evaluate(() => { localStorage.clear(); sessionStorage.clear(); });
  await page.goto('/components');
  await expect(page).toHaveURL(/\/login$/);
  await page.route('**/login', route => route.fulfill({ status: 401, json: { detail: 'Incorrect PIN.' } }));
  await page.getByLabel('6-digit PIN').fill('000000');
  await page.getByRole('button', { name: 'Continue' }).click();
  await expect(page.getByRole('alert')).toHaveText('Incorrect PIN.');
  expect(await page.evaluate(() => localStorage.getItem('authed'))).toBeNull();
  await page.route('**/login', route => route.fulfill({ json: { status: 'ok' } }));
  await page.getByLabel('6-digit PIN').fill('123456');
  await page.getByRole('button', { name: 'Continue' }).click();
  await expect(page).toHaveURL(/\/enhanced-debate\/configuration$/);
  expect(await page.evaluate(() => localStorage.getItem('authed'))).toBe('1');
  expect(await page.evaluate(() => sessionStorage.length)).toBe(0);
  await page.goto('/components');
  await page.reload();
  await expect(page.getByRole('heading', { name: '50/50 Debate Question Generator' })).toBeVisible();
});

test('mobile table scrolls horizontally without overflowing the page', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await page.route(endpoint, route => route.fulfill({ json: fixture() }));
  await page.goto('/components');
  await page.getByRole('button', { name: 'Generate 50 Questions' }).click();
  await page.locator('.question-list > summary').click();
  await expect(page.locator('tbody tr:visible')).toHaveCount(50);
  expect(await page.locator('.question-table-scroll').evaluate(el => el.scrollWidth > el.clientWidth)).toBe(true);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
});
