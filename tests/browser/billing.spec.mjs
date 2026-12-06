import { test, expect } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';

const password = process.env.PILOT_REVIEW_PASSWORD;
if (!password || password.length < 16) throw new Error('Set an ephemeral review password.');

test.beforeEach(async ({ page, baseURL }) => {
  await page.route('**/*', route => new URL(route.request().url()).origin === new URL(baseURL).origin
    ? route.continue() : route.abort());
});

async function login(page, state, viewport) {
  await page.goto('/accounts/login/?next=/billing/');
  await page.getByRole('textbox', { name: 'Email:', exact: true })
    .fill(`billing-${state}-${viewport}@pilot.example.test`);
  await page.getByRole('textbox', { name: 'Password:', exact: true }).fill(password);
  await page.getByRole('button', { name: 'Sign In', exact: true }).click();
  await expect(page).toHaveURL(/\/billing\/$/);
}

async function audit(page) {
  const result = await new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa']).analyze();
  expect(result.violations).toEqual([]);
  for (const width of [320, 390, 640, 1024, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  }
}

test('owner confirms end-of-period cancellation and retains paid access', async ({ page }, info) => {
  await login(page, 'active', info.project.name);
  await page.getByRole('link', { name: 'Stop renewals', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Stop subscription renewals', exact: true })).toBeVisible();
  await expect(page.getByText('Your current paid period ends', { exact: false })).toBeVisible();
  await audit(page);
  await page.setViewportSize(info.project.use.viewport);
  await page.screenshot({ path: `phase6-artifacts/billing-cancel-${info.project.name}.png`, fullPage: true });
  await page.getByRole('checkbox').check();
  await page.getByRole('button', { name: 'Confirm stop renewals', exact: true }).click();
  await expect(page).toHaveURL(/\/billing\/$/);
  await expect(page.getByText('Subscription access is current.', { exact: true })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Stop renewals', exact: true })).toHaveCount(0);
  await expect(page.getByText('Renewals stop at the end of your paid period:', { exact: false })).toBeVisible();
  await page.reload();
  await expect(page.getByText('Renewals stop at the end of your paid period:', { exact: false })).toBeVisible();
  await audit(page);
});

test('uncertain cancellation shows a review state and cannot be resubmitted', async ({ page }, info) => {
  await login(page, 'uncertain', info.project.name);
  await expect(page.getByText('Cancellation needs verification.', { exact: false })).toBeVisible();
  await page.goto('/billing/cancel/');
  await expect(page.getByText('Your cancellation needs verification.', { exact: false })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Confirm stop renewals', exact: true })).toHaveCount(0);
  await audit(page);
});
