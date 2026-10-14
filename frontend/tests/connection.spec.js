import { test, expect } from '@playwright/test';

test('frontend button connects to health endpoint', async ({ page }) => {
  if (!process.env.FRONTEND_URL) {
    await page.route('**/health', route => route.fulfill({
      contentType: 'application/json', body: JSON.stringify({ status: 'ok' }),
    }));
  }
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Multi-Agent Debate Room — Deployment Test' })).toBeVisible();
  const health = page.waitForResponse(response => response.url().endsWith('/health'));
  await page.getByRole('button', { name: 'Test API connection' }).click();
  const response = await health;
  expect(response.status()).toBe(200);
  expect(await response.json()).toEqual({ status: 'ok' });
  if (process.env.API_URL) expect(response.url()).toBe(`${process.env.API_URL}/health`);
  await expect(page.getByRole('status')).toHaveText('Success: API is healthy and connected.');
});

test('API failure is visible and allows retry', async ({ page }) => {
  test.skip(Boolean(process.env.FRONTEND_URL), 'Do not intercept the deployed verification.');
  await page.route('**/health', route => route.fulfill({ status: 503, body: 'Unavailable' }));
  await page.goto('/');
  await page.getByRole('button', { name: 'Test API connection' }).click();
  await expect(page.getByRole('status')).toContainText('Connection failed: API returned HTTP 503');
  await expect(page.getByRole('button')).toBeEnabled();
});
