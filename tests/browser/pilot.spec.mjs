import { readFile } from 'node:fs/promises';
import { test, expect } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';

const password = process.env.PILOT_REVIEW_PASSWORD;
if (!password || password.length < 16) throw new Error('Set an ephemeral review password.');

const ownerPaths = [
  '/dashboard/', '/customers/', '/customers/new/', '/catalog/', '/catalog/new/',
  '/invoices/', '/invoices/new/', '/invoices/settings/', '/reports/', '/reports/financial/',
  '/dashboard/pilot/', '/tenants/team/', '/billing/', '/billing/choose/',
];

async function login(page, email = 'owner-a@pilot.example.test') {
  await page.goto('/accounts/login/?next=/dashboard/');
  await page.getByRole('textbox', { name: 'Email:', exact: true }).fill(email);
  await page.getByRole('textbox', { name: 'Password:', exact: true }).fill(password);
  await page.getByRole('button', { name: 'Sign In', exact: true }).click();
  await expect(page).toHaveURL(/\/dashboard\/$/);
}

async function audit(page, info, label, assertClean = true) {
  const result = await new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa']).analyze();
  await info.attach(`accessibility-${label}`, {
    body: JSON.stringify(result.violations, null, 2), contentType: 'application/json',
  });
  const findings = result.violations.map(violation => ({
    page: label, rule: violation.id,
    nodes: violation.nodes.map(node => ({ target: node.target, issue: node.failureSummary })),
  }));
  if (assertClean) expect(findings, `${label}: automated accessibility violations`).toEqual([]);
  return findings;
}

test.beforeEach(async ({ page, baseURL }) => {
  await page.route('**/*', route => {
    if (new URL(route.request().url()).origin === new URL(baseURL).origin) return route.continue();
    return route.abort();
  });
});

test('default owner login offers Basic and Pro and saves the selected plan before checkout', async ({ page }, info) => {
  await page.goto('/accounts/login/');
  await page.getByRole('textbox', { name: 'Email:', exact: true }).fill('owner-a@pilot.example.test');
  await page.getByRole('textbox', { name: 'Password:', exact: true }).fill(password);
  await page.getByRole('button', { name: 'Sign In', exact: true }).click();
  await expect(page).toHaveURL(/\/billing\/choose\/$/);
  await expect(page.getByRole('img', { name: 'Kanakku Basic', exact: true })).toBeVisible();
  await expect(page.getByRole('img', { name: 'Kanakku Pro', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Choose Basic', exact: true })).toBeVisible();
  await audit(page, info, 'plan-choice');
  await page.getByRole('button', { name: 'Choose Pro', exact: true }).click();
  await expect(page).toHaveURL(/\/billing\/review\/$/);
  await expect(page.getByRole('heading', { name: 'Pro', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Razorpay checkout unavailable', exact: true })).toBeDisabled();
  await audit(page, info, 'plan-review');
  await page.getByRole('link', { name: 'Change plan', exact: true }).click();
  await expect(page).toHaveURL(/\/billing\/choose\/$/);
});

test('keyboard skip link and login page accessibility', async ({ page }, info) => {
  await page.goto('/accounts/login/');
  await page.keyboard.press('Tab');
  await expect(page.getByRole('link', { name: 'Skip to main content', exact: true })).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(page.locator('#main-content')).toBeFocused();
  await audit(page, info, 'login');
});

test('owner screens have labels, contrast and bounded layouts', async ({ page }, info) => {
  await login(page);
  const findings = [];
  for (const path of ownerPaths) {
    const response = await page.goto(path);
    expect(response.status()).toBe(200);
    await expect(page.getByRole('main')).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth
      <= document.documentElement.clientWidth + 1)).toBe(true);
    findings.push(...await audit(page, info, path.replaceAll('/', '-'), false));
  }
  expect(findings, 'Accessibility findings across all owner screens').toEqual([]);
});

test('core screens reflow at narrow widths and the sidebar breakpoint', async ({ page }, info) => {
  test.skip(info.project.name !== 'desktop', 'One viewport matrix is sufficient');
  await login(page);
  for (const width of [320, 640, 1024]) {
    await page.setViewportSize({ width, height: 900 });
    for (const path of ownerPaths) {
      expect((await page.goto(path)).status()).toBe(200);
      expect(new URL(page.url()).pathname).toBe(path);
      const layout = await page.evaluate(() => {
        const available = document.documentElement.clientWidth;
        const outside = [...document.querySelectorAll('main input, main select, main textarea, main button')]
          .filter(el => !el.closest('.overflow-x-auto'))
          .filter(el => el.getClientRects().length && getComputedStyle(el).visibility !== 'hidden')
          .filter(el => {
            const rect = el.getBoundingClientRect();
            return rect.left < -1 || rect.right > available + 1;
          }).map(el => el.id || el.name || el.textContent.trim());
        return { overflow: document.documentElement.scrollWidth > available + 1, outside };
      });
      expect(layout, `${path} at ${width}px`).toEqual({ overflow: false, outside: [] });
      for (const region of await page.locator('main .overflow-x-auto').all()) {
        await expect(region).toHaveAttribute('tabindex', '0');
        await expect(region).toHaveAttribute('role', 'region');
        await expect(region).toHaveAccessibleName(/\S/);
      }
    }
  }
});

test('narrow invoice tables can be focused and scrolled with the keyboard', async ({ page }, info) => {
  test.skip(info.project.name !== 'desktop', 'One narrow keyboard check is sufficient');
  await page.setViewportSize({ width: 320, height: 900 });
  await login(page);
  await page.goto('/invoices/');
  const href = await page.locator('main tbody a[href^="/invoices/"]').first().getAttribute('href');
  expect((await page.goto(href)).status()).toBe(200);
  for (const name of ['Invoice items', 'Payments']) {
    const region = page.getByRole('region', { name, exact: true });
    await expect(region).toHaveAttribute('tabindex', '0');
    await region.press('ArrowRight');
    await expect(region).toBeFocused();
    await expect.poll(() => region.evaluate(el => el.scrollLeft)).toBeGreaterThan(0);
  }
});

test('login errors remain labelled and readable', async ({ page }, info) => {
  await page.goto('/accounts/login/');
  await page.getByRole('textbox', { name: 'Email:', exact: true }).fill('no-such-user@pilot.example.test');
  await page.getByRole('textbox', { name: 'Password:', exact: true }).fill('Invalid-Review-Password-Only-61!');
  await page.getByRole('button', { name: 'Sign In', exact: true }).click();
  await expect(page).toHaveURL(/\/accounts\/login\/$/);
  await expect(page.locator('.errorlist')).toBeVisible();
  await audit(page, info, 'login-error');
});

test('owner issues an invoice, records partial and final payments and downloads PDF', async ({ page }) => {
  await login(page);
  await page.goto('/invoices/new/');
  await page.locator('select[name="customer"]').selectOption({ label: 'Review A customer 000' });
  await page.locator('select[name="buyer_state"]').selectOption('27');
  await page.locator('select[name="place_of_supply"]').selectOption('27');
  await page.locator('textarea[name="delivery_address"]').fill('12 Synthetic Road, Mumbai 400001');
  await page.locator('input[name="supported_supply"]').check();
  await page.locator('select[name="lines-0-item"]').selectOption({ label: 'Review A service 00' });
  await page.locator('input[name="lines-0-description"]').fill('Browser pilot acceptance');
  await page.locator('input[name="lines-0-quantity"]').fill('1');
  await page.locator('input[name="lines-0-unit_price"]').fill('100');
  await page.getByRole('button', { name: 'Save draft', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Issue invoice', exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Issue invoice', exact: true }).click();
  await expect(page.getByRole('link', { name: 'Edit draft', exact: true })).toHaveCount(0);
  const invoiceURL = page.url();
  for (const amount of ['50', '68']) {
    await page.locator('summary').filter({ hasText: 'Record payment' }).click();
    await page.locator('input[name="amount"]').fill(amount);
    await page.getByRole('button', { name: 'Save payment', exact: true }).click();
    if (amount === '50') await expect(page.getByText('Partially paid', { exact: true })).toBeVisible();
  }
  await expect(page.getByText('Paid', { exact: true })).toBeVisible();
  expect(await page.getByRole('main').innerText()).toMatch(/Net payments\s+118\.00\s+Outstanding\s+0\.00/);
  const downloadPromise = page.waitForEvent('download');
  await page.getByRole('link', { name: 'Download PDF', exact: true }).click();
  const download = await downloadPromise;
  expect((await readFile(await download.path())).subarray(0, 4).toString()).toBe('%PDF');
  const menu = page.locator('summary[aria-label="Open account and business menu"]');
  if (await menu.isVisible()) await menu.press('Enter');
  await page.getByRole('button', { name: 'Sign out', exact: true }).filter({ visible: true }).click();
  await login(page, 'owner-b@pilot.example.test');
  const foreign = await page.goto(invoiceURL);
  expect(foreign.status()).toBe(404);
  await expect(page.getByText('Browser pilot acceptance', { exact: true })).toHaveCount(0);
});

test('viewer cannot create invoices or access the owner pilot guide', async ({ page }) => {
  await login(page, 'viewer@pilot.example.test');
  expect((await page.goto('/invoices/new/')).status()).toBe(403);
  expect((await page.goto('/dashboard/pilot/')).status()).toBe(403);
});

test('mobile menu opens from the keyboard and reaches workspace links', async ({ page }, info) => {
  test.skip(info.project.name !== 'mobile', 'Mobile navigation only');
  await login(page);
  const menu = page.locator('summary[aria-label="Open account and business menu"]');
  await menu.press('Enter');
  await expect(page.getByRole('link', { name: 'Overview', exact: true })).toBeVisible();
  await menu.press('Tab');
  await expect(page.getByRole('link', { name: 'Overview', exact: true })).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL(/\/dashboard\/$/);
});
