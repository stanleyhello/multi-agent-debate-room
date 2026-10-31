import { test, expect } from '@playwright/test';

test('archive navigation, direct links and refresh show an honest layout prototype', async ({ page }) => {
  const apiRequests = [];
  page.on('request', request => {
    if (request.resourceType() === 'fetch' || request.resourceType() === 'xhr') {
      apiRequests.push(request.url());
    }
  });
  await page.goto('/');
  await page.evaluate(() => { window.spaNavigationMarker = 'preserved'; });
  await page.getByRole('navigation', { name: 'Main navigation' })
    .getByRole('link', { name: 'Debate Archive', exact: true }).click();
  await expect(page).toHaveURL(/\/debate-archive$/);
  expect(await page.evaluate(() => window.spaNavigationMarker)).toBe('preserved');

  for (const reload of [false, true]) {
    if (reload) await page.reload();
    await expect(page.getByRole('heading', { name: 'Debate Archive', level: 1 })).toBeVisible();
    await expect(page.locator('#archive-instructions')).toContainText('Layout preview only');
    await expect(page.locator('#archive-instructions')).toContainText('Completed debates are not saved here');
    await expect(page.locator('#archive-instructions')).toContainText('rename a debate only');
    const rows = page.getByRole('list', { name: 'Sample Archived Debates' }).getByRole('listitem');
    await expect(rows).toHaveCount(9);
    for (let index = 0; index < 9; index++) {
      const row = rows.nth(index);
      await expect(row).toContainText(`Sample debate ${String(index + 1).padStart(2, '0')}`);
      await expect(row.locator('time')).toHaveAttribute('datetime', /^2026-09-0[1-9]$/);
      await expect(row.getByRole('button', { name: /^Update Sample debate/ })).toBeDisabled();
      await expect(row.getByRole('button', { name: /^Delete Sample debate/ })).toBeDisabled();
    }
  }
  await page.goto('/es/debate-archive?view=sample#archive-section-title');
  await expect(page).toHaveURL(/\/debate-archive\?view=sample#archive-section-title$/);
  await expect(page.getByRole('heading', { name: 'Debate Archive', level: 1 })).toBeVisible();
  expect(apiRequests).toEqual([]);
});

test('archive layout keeps name/date and both actions visible on desktop and mobile', async ({ page }) => {
  for (const width of [1280, 1024, 390, 320]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto('/debate-archive');
    await expect(page.getByRole('heading', { level: 1 })).toHaveCSS('text-align', 'center');
    await expect(page.getByRole('heading', { level: 2 })).toHaveCSS('text-align', 'center');
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    const firstRow = page.locator('.archive-row').first();
    for (const selector of ['.archive-summary', 'button']) {
      for (const element of await firstRow.locator(selector).all()) {
        await expect(element).toBeVisible();
        const box = await element.boundingBox();
        expect(box.x).toBeGreaterThanOrEqual(0);
        expect(box.x + box.width).toBeLessThanOrEqual(width);
      }
    }
    if (width < 992) {
      await page.getByRole('button', { name: 'Toggle navigation' }).click();
    }
    await expect(page.getByRole('navigation', { name: 'Main navigation' })
      .getByRole('link', { name: 'Debate Archive', exact: true })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  }
});
