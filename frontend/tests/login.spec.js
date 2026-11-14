/*
File Name:   login.spec.js
Description:  Playwright tests for login functionality
Covers PIN entry, incorrect attempts, and remembered login without paid inference.
Playwright supplies the local login state; tests skip deployed targets to avoid writes.

Created On:  11/12/2026
Created By:  Thane Thompson
Assistance Tool:  Github Copilot Fusion
Modification:  Created Playwright testing PIN login

Last Modified On: 
Last Modified By: 
*/
import { test, expect } from '@playwright/test';

test.beforeEach(() => {
  test.skip(Boolean(process.env.FRONTEND_URL), 'Local login and routing checks only.');
});

test('remembered login opens configuration at the root URL and after reload', async ({ page }) => {
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto('/');
  await expect(page).toHaveURL(/\/enhanced-debate\/configuration$/);
  await expect(page.getByRole('heading', { name: 'Debate Configuration', exact: true })).toBeVisible();
  await expect(page.getByLabel('6-digit PIN')).toHaveCount(0);
  await page.reload();
  await expect(page.getByRole('heading', { name: 'Debate Configuration', exact: true })).toBeVisible();
  await page.goto('/');
  await expect(page).toHaveURL(/\/enhanced-debate\/configuration$/);
  expect(errors).toEqual([]);
});

test('root bookmarks preserve query strings and hashes without redirect loops', async ({ page }) => {
  for (const root of ['/', '/en', '/es']) {
    await page.goto(`${root}?source=bookmark#content`);
    await expect(page).toHaveURL(url => url.pathname === '/enhanced-debate/configuration'
      && url.search === '?source=bookmark' && url.hash === '#content');
    await expect(page.getByRole('heading', { name: 'Debate Configuration', exact: true })).toBeVisible();
  }
});

test.describe('Fresh browser', () => {
  test.use({ storageState: { cookies: [], origins: [] } });

  test('root prompts for PIN and remembers a successful login', async ({ page }) => {
    let attempts = 0;
    await page.route('**/login', route => {
      if (route.request().method() !== 'POST') return route.continue();
      const { pin } = route.request().postDataJSON();
      attempts++;
      return route.fulfill(pin === '123456'
        ? { json: { status: 'ok' } }
        : { status: 401, json: { detail: 'Incorrect PIN.' } });
    });
    await page.goto('/');
    await expect(page).toHaveURL(/\/login$/);
    await expect(page.getByLabel('6-digit PIN')).toBeVisible();
    await page.getByLabel('6-digit PIN').fill('000000');
    await page.getByRole('button', { name: 'Continue' }).click();
    await expect(page.getByRole('alert')).toHaveText('Incorrect PIN.');
    expect(await page.evaluate(() => localStorage.getItem('authed'))).toBeNull();
    await page.getByLabel('6-digit PIN').fill('123456');
    await page.getByRole('button', { name: 'Continue' }).click();
    await expect(page).toHaveURL(/\/enhanced-debate\/configuration$/);
    await expect(page.getByRole('heading', { name: 'Debate Configuration', exact: true })).toBeVisible();
    expect(await page.evaluate(() => localStorage.getItem('authed'))).toBe('1');
    await page.goto('/');
    await page.reload();
    await expect(page.getByRole('heading', { name: 'Debate Configuration', exact: true })).toBeVisible();
    expect(attempts).toBe(2);
  });
});
