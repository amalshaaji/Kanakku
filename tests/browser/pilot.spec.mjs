import { readFile } from 'node:fs/promises';
import { test, expect } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';

const password = process.env.PILOT_REVIEW_PASSWORD;
if (!password || password.length < 16) throw new Error('Set an ephemeral review password.');

const ownerPaths = [
  '/dashboard/', '/customers/', '/customers/new/', '/catalog/', '/catalog/new/',
  '/invoices/', '/invoices/new/', '/invoices/settings/', '/reports/', '/reports/financial/', '/reports/operations/', '/reports/profitability/',
  '/dashboard/pilot/', '/tenants/team/', '/billing/', '/billing/choose/', '/suppliers/', '/suppliers/new/', '/purchase-orders/', '/purchase-orders/new/', '/inventory/', '/inventory/warehouses/', '/inventory/warehouses/new/', '/inventory/movements/', '/inventory/transfers/new/', '/inventory/reorder/', '/inventory/opening/new/', '/inventory/stocktakes/new/', '/inventory/adjustments/', '/inventory/dispatches/',
];

async function login(page, email = 'owner-a@pilot.example.test') {
  await page.goto('/accounts/login/?next=/dashboard/');
  await page.getByRole('textbox', { name: 'Work email', exact: true }).fill(email);
  await page.locator('input[name="password"]').fill(password);
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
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

test('default owner login reaches workspace and optional plan selection remains available', async ({ page }, info) => {
  await page.goto('/accounts/login/');
  await page.getByRole('textbox', { name: 'Work email', exact: true }).fill('owner-a@pilot.example.test');
  await page.locator('input[name="password"]').fill(password);
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  await expect(page).toHaveURL(/\/dashboard\/$/);
  await page.goto('/billing/choose/');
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
  await page.getByRole('textbox', { name: 'Work email', exact: true }).fill('no-such-user@pilot.example.test');
  await page.locator('input[name="password"]').fill('Invalid-Review-Password-Only-61!');
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  await expect(page).toHaveURL(/\/accounts\/login\/$/);
  await expect(page.locator('.errorlist')).toBeVisible();
  await audit(page, info, 'login-error');
});

test('owner issues an invoice, records partial and final payments and downloads PDF', async ({ page }) => {
  await login(page);
  await page.goto('/invoices/new/');
  await page.locator('#invoice-customer-search').fill('Review A customer 000');
  await page.locator('.invoice-extra-details > summary').click();
  await page.locator('select[name="buyer_state"]').selectOption('27');
  await page.locator('select[name="place_of_supply"]').selectOption('27');
  await page.locator('textarea[name="delivery_address"]').fill('12 Synthetic Road, Mumbai 400001');
  await page.locator('select[name="lines-0-item"]').selectOption({ label: 'Review A service 00' });
  await page.locator('.invoice-line-description > summary').first().click();
  await page.locator('input[name="lines-0-description"]').fill('Browser pilot acceptance');
  await page.locator('input[name="lines-0-quantity"]').fill('1');
  await page.locator('input[name="lines-0-unit_price"]').fill('100');
  await page.locator('input[name="supported_supply"]').check();
  await page.getByRole('button', { name: 'Save draft', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Issue invoice', exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Issue invoice', exact: true }).click();
  await expect(page.getByRole('link', { name: 'Edit draft', exact: true })).toHaveCount(0);
  const invoiceURL = page.url();
  for (const amount of ['50', '68']) {
    await page.getByRole('link', { name: 'Record payment', exact: true }).click();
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
  const accountMenu = page.locator('details.mobile-account');
  const menu = accountMenu.locator('summary[aria-label="Open account and business menu"]');
  await menu.press('Enter');
  await expect(accountMenu.getByRole('link', { name: 'Overview', exact: true })).toBeVisible();
  await menu.press('Tab');
  await expect(accountMenu.getByRole('link', { name: 'New bill', exact: true })).toBeFocused();
  await page.keyboard.press('Tab');
  await expect(accountMenu.getByRole('link', { name: 'Overview', exact: true })).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL(/\/dashboard\/$/);
});


test('owner manages supplier contacts and archive history', async ({ page }, info) => {
  await login(page);
  await page.goto('/suppliers/new/');
  await audit(page, info, 'supplier-form');
  const name = `Supplier ${info.project.name} ${Date.now()}`;
  await page.getByRole('textbox', {name:'Supplier name', exact:true}).fill(name);
  await page.getByLabel('Email', {exact:true}).fill('supplier@example.test');
  await page.getByLabel('Country', {exact:true}).fill('IN');
  await page.getByRole('button', {name:'Save supplier', exact:true}).click();
  await expect(page.getByRole('heading', {name, exact:true})).toBeVisible();
  await audit(page, info, 'supplier-detail');
  await page.getByRole('link', {name:'Edit', exact:true}).click();
  await page.getByLabel('Phone', {exact:true}).fill('+91 98765 43210');
  await page.getByRole('button', {name:'Save changes', exact:true}).click();
  await expect(page.getByRole('link', {name:'+91 98765 43210', exact:true})).toBeVisible();
  await page.getByRole('button', {name:'Archive', exact:true}).click();
  await expect(page.getByRole('button', {name:'Restore', exact:true})).toBeVisible();
  await page.getByRole('button', {name:'Restore', exact:true}).click();
  await page.goto('/suppliers/?q='+encodeURIComponent(name));
  await expect(page.getByRole('link', {name, exact:true})).toBeVisible();
});

test('owner drafts, edits, issues and cancels a purchase order', async ({ page }, info) => {
  await login(page);
  const supplier = `PO supplier ${info.project.name} ${Date.now()}`;
  await page.goto('/suppliers/new/');
  await page.getByRole('textbox', {name:'Supplier name', exact:true}).fill(supplier);
  await page.getByRole('button', {name:'Save supplier', exact:true}).click();
  await page.getByRole('heading', {name:supplier, exact:true}).waitFor();
  await page.goto('/purchase-orders/new/');
  await audit(page, info, 'purchase-order-form');
  await page.getByRole('combobox', {name:'Supplier', exact:true}).selectOption({label:supplier});
  await page.locator('#id_order_date').fill('2026-12-03');
  await page.locator('#id_lines-0-item').selectOption({label:'Review A service 00'});
  await page.locator('#id_lines-0-quantity').fill('3');
  await page.locator('#id_lines-0-unit_price').fill('0.335');
  const index = Number(await page.locator('#id_lines-TOTAL_FORMS').inputValue());
  await page.getByRole('button', {name:'Add order line', exact:true}).click();
  await expect(page.locator(`#id_lines-${index}-item`)).toBeFocused();
  await page.locator(`#id_lines-${index}-item`).selectOption({label:'Review A service 01'});
  await page.locator(`#id_lines-${index}-quantity`).fill('0.1');
  await page.locator(`#id_lines-${index}-unit_price`).fill('0.05');
  await page.getByRole('button', {name:'Save purchase order draft', exact:true}).click();
  await expect(page.getByText('Order total before tax: INR 1.02', {exact:true})).toBeVisible();
  await page.getByRole('link', {name:'Edit draft', exact:true}).click();
  await page.locator('#id_lines-0-quantity').fill('4');
  await page.getByRole('button', {name:'Save purchase order draft', exact:true}).click();
  await expect(page.getByText('Order total before tax: INR 1.35', {exact:true})).toBeVisible();
  await page.getByRole('button', {name:'Issue purchase order', exact:true}).click();
  await expect(page.getByRole('heading', {name:/^PO-\d+$/})).toBeVisible();
  await expect(page.getByRole('link', {name:'Edit draft', exact:true})).toHaveCount(0);
  await audit(page, info, 'purchase-order-issued');
  await page.getByRole('textbox', {name:'Cancellation reason', exact:true}).fill('Supplier cannot fulfil this order.');
  await page.getByRole('button', {name:'Cancel purchase order', exact:true}).click();
  await expect(page.getByText('Cancelled', {exact:true})).toBeVisible();
  await expect(page.getByText(/Reason: Supplier cannot fulfil this order/)).toBeVisible();
  await page.screenshot({path:`phase6-artifacts/purchase-order-${info.project.name}.png`,fullPage:true});
});

test('owner receives partial goods, transfers stock and corrects a receipt', async ({ page }, info) => {
  await login(page);
  const stamp = `${info.project.name === 'mobile' ? 'M' : 'D'}-${Date.now()}`;
  const product = `Inventory product ${stamp}`;
  const supplier = `Inventory supplier ${stamp}`;
  const mainCode = `MAIN-${stamp}`;
  const shopCode = `SHOP-${stamp}`;
  const mainName = `Main ${stamp}`;
  const shopName = `Shop ${stamp}`;
  async function createWarehouse(code, name) {
    await page.goto('/inventory/warehouses/new/');
    await page.getByRole('textbox', {name:'Code', exact:true}).fill(code);
    await page.getByRole('textbox', {name:'Name', exact:true}).fill(name);
    await page.getByRole('button', {name:'Save warehouse', exact:true}).click();
    await expect(page).toHaveURL(/\/inventory\/warehouses\/$/);
  }
  await createWarehouse(mainCode, mainName);
  await createWarehouse(shopCode, shopName);
  await page.goto('/catalog/new/');
  await page.getByRole('textbox', {name:'Name', exact:true}).fill(product);
  await page.getByRole('combobox', {name:'Kind', exact:true}).selectOption('product');
  await page.locator('#id_unit').fill('pcs');
  await page.locator('#id_price').fill('5');
  await page.locator('#id_hsn_sac').fill('8471');
  await page.locator('#id_tax_treatment').selectOption('taxable');
  await page.locator('#id_tax_rate').fill('18');
  await page.getByRole('button', {name:'Save item', exact:true}).click();
  await expect(page.getByRole('heading', {name:product, exact:true})).toBeVisible();
  await page.goto('/suppliers/new/');
  await page.getByRole('textbox', {name:'Supplier name', exact:true}).fill(supplier);
  await page.getByRole('button', {name:'Save supplier', exact:true}).click();
  await expect(page.getByRole('heading', {name:supplier, exact:true})).toBeVisible();
  await page.goto('/purchase-orders/new/');
  await page.getByRole('combobox', {name:'Supplier', exact:true}).selectOption({label:supplier});
  await page.locator('#id_order_date').fill('2026-12-03');
  await page.locator('#id_lines-0-item').selectOption({label:product});
  await page.locator('#id_lines-0-quantity').fill('10');
  await page.locator('#id_lines-0-unit_price').fill('2.50');
  await page.getByRole('button', {name:'Save purchase order draft', exact:true}).click();
  await page.getByRole('button', {name:'Issue purchase order', exact:true}).click();
  const orderUrl = page.url();
  await page.getByRole('link', {name:'Receive goods', exact:true}).click();
  await audit(page, info, 'goods-receipt-form');
  await page.getByRole('combobox', {name:'Warehouse', exact:true}).selectOption({label:`${mainCode} — ${mainName}`});
  await page.locator('#id_received_on').fill('2026-12-03');
  await page.getByRole('textbox', {name:'Delivery reference', exact:true}).fill(`DN-1-${stamp}`);
  await page.locator('#id_lines-0-quantity').fill('4');
  await page.getByRole('button', {name:'Post goods receipt', exact:true}).click();
  await expect(page.getByRole('heading', {name:/^GR-/})).toBeVisible();
  const receiptUrl = page.url();
  await audit(page, info, 'goods-receipt-detail');
  await page.goto(orderUrl);
  const orderRow = () => page.getByRole('region', {name:'Purchase order lines', exact:true}).getByRole('row').filter({hasText:product});
  await expect(orderRow().getByRole('cell').nth(3)).toHaveText('6');
  await page.getByRole('link', {name:'Receive goods', exact:true}).click();
  await page.getByRole('combobox', {name:'Warehouse', exact:true}).selectOption({label:`${mainCode} — ${mainName}`});
  await page.locator('#id_received_on').fill('2026-12-03');
  await page.getByRole('textbox', {name:'Delivery reference', exact:true}).fill(`DN-2-${stamp}`);
  await page.locator('#id_lines-0-quantity').fill('7');
  await page.getByRole('button', {name:'Post goods receipt', exact:true}).click();
  await expect(page.getByRole('alert')).toContainText('exceeds the remaining quantity');
  await page.locator('#id_lines-0-quantity').fill('6');
  await page.getByRole('button', {name:'Post goods receipt', exact:true}).click();
  await expect(page.getByRole('heading', {name:/^GR-/})).toBeVisible();
  await page.goto('/inventory/reorder/');
  await page.getByRole('combobox', {name:'Warehouse', exact:true}).selectOption({label:`${mainCode} — ${mainName}`});
  await page.getByRole('combobox', {name:'Product', exact:true}).selectOption({label:product});
  await page.locator('#id_reorder_point').fill('2');
  await page.getByRole('button', {name:'Save reorder point', exact:true}).click();
  async function transfer(source, destination, quantity) {
    await page.goto('/inventory/transfers/new/');
    await page.getByRole('combobox', {name:'From warehouse', exact:true}).selectOption({label:source});
    await page.getByRole('combobox', {name:'To warehouse', exact:true}).selectOption({label:destination});
    await page.getByRole('combobox', {name:'Product', exact:true}).selectOption({label:product});
    await page.getByRole('spinbutton', {name:'Quantity', exact:true}).fill(quantity);
    await page.getByRole('button', {name:'Post transfer', exact:true}).click();
    await expect(page.getByRole('heading', {name:/^TR-/})).toBeVisible();
  }
  await transfer(`${mainCode} — ${mainName}`, `${shopCode} — ${shopName}`, '8');
  await audit(page, info, 'stock-transfer-detail');
  await page.goto('/inventory/?low=1');
  const stockRow = page.getByRole('row').filter({hasText:mainCode}).filter({hasText:product});
  await expect(stockRow.getByRole('cell').nth(1)).toHaveText('2');
  await expect(stockRow.getByText('Low stock', {exact:true})).toBeVisible();
  await page.goto(receiptUrl);
  await page.getByRole('textbox', {name:'Reversal reason', exact:true}).fill('Delivery note corrected');
  await page.getByRole('button', {name:'Reverse goods receipt', exact:true}).click();
  await expect(page.getByRole('alert').first()).toContainText('not enough stock');
  await transfer(`${shopCode} — ${shopName}`, `${mainCode} — ${mainName}`, '2');
  await page.goto(receiptUrl);
  await page.getByRole('textbox', {name:'Reversal reason', exact:true}).fill('Delivery note corrected');
  await page.getByRole('button', {name:'Reverse goods receipt', exact:true}).click();
  await expect(page.getByText(/Receipt reversed .*Reason: Delivery note corrected/)).toBeVisible();
  await page.goto(orderUrl);
  await expect(orderRow().getByRole('cell').nth(3)).toHaveText('4');
  await page.goto('/inventory/movements/?q='+encodeURIComponent(product));
  await expect(page.getByRole('cell', {name:'Receipt reversal', exact:true})).toBeVisible();
  await audit(page, info, 'stock-movement-history');
  await page.goto('/inventory/?low=1&q='+encodeURIComponent(product));
  await audit(page, info, 'low-stock-alert');
  await expect(page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).resolves.toBe(true);
  await page.screenshot({path:`phase6-artifacts/inventory-${info.project.name}.png`,fullPage:true});
});

test('owner filters operational reports and downloads controlled CSVs', async ({ page }, info) => {
  await login(page);
  await page.goto('/reports/operations/');
  await expect(page.getByRole('heading', {name:'Purchase and inventory reports', exact:true})).toBeVisible();
  await audit(page, info, 'operations-report');
  await page.locator('#id_start').fill('2026-12-03');
  await page.locator('#id_end').fill('2026-12-03');
  await page.locator('#id_warehouse').selectOption({index:1});
  await page.getByRole('button', {name:'Apply report filters', exact:true}).click();
  await expect(page.getByRole('region', {name:'Current warehouse stock report', exact:true})).toBeVisible();
  for (const [label, filename] of [
    ['Export purchase orders CSV','purchase-orders.csv'],
    ['Export outstanding goods CSV','outstanding-goods.csv'],
    ['Export stock balances CSV','stock-balances.csv'],
    ['Export stock movements CSV','stock-movements.csv'],
  ]) {
    const pending = page.waitForEvent('download');
    await page.getByRole('link', {name:label, exact:true}).click();
    const download = await pending;
    expect(download.suggestedFilename()).toBe(filename);
    const csv = await readFile(await download.path(), 'utf8');
    expect(csv.startsWith('as_of_utc,')).toBe(true);
  }
  await expect(page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).resolves.toBe(true);
  await page.screenshot({path:`phase6-artifacts/operations-${info.project.name}.png`,fullPage:true});
  await page.locator('#id_start').fill('2026-12-04');
  await page.getByRole('button', {name:'Apply report filters', exact:true}).click();
  await expect(page.getByRole('alert')).toContainText('start date must be on or before');
  await expect(page.getByRole('link', {name:'Export stock balances CSV', exact:true})).toHaveCount(0);
});

test('viewer reads operational reports but cannot export them', async ({ page }) => {
  await login(page, 'viewer@pilot.example.test');
  await page.goto('/reports/operations/');
  await expect(page.getByRole('heading', {name:'Purchase and inventory reports', exact:true})).toBeVisible();
  await expect(page.getByRole('link', {name:/^Export .* CSV$/})).toHaveCount(0);
  const response = await page.goto('/reports/exports/operations/stock-balances.csv');
  expect(response.status()).toBe(403);
});

test('owner reviews opening stock and physical stocktakes with permanent history', async ({ page }, info) => {
  await login(page);
  const stamp = `${info.project.name}-${Date.now()}`;
  const code = `COUNT-${stamp}`.slice(0,32).toUpperCase();
  const product = `Counted product ${stamp}`;
  await page.goto('/inventory/warehouses/new/');
  await page.getByRole('textbox', {name:'Code', exact:true}).fill(code);
  await page.getByRole('textbox', {name:'Name', exact:true}).fill('Count warehouse');
  await page.getByRole('button', {name:'Save warehouse', exact:true}).click();
  await page.goto('/catalog/new/');
  await page.getByRole('textbox', {name:'Name', exact:true}).fill(product);
  await page.locator('#id_kind').selectOption('product');
  await page.locator('#id_unit').fill('pcs');
  await page.locator('#id_price').fill('5');
  await page.locator('#id_hsn_sac').fill('8471');
  await page.locator('#id_tax_treatment').selectOption('taxable');
  await page.locator('#id_tax_rate').fill('18');
  await page.getByRole('button', {name:'Save item', exact:true}).click();
  async function review(path, quantity, reason, cost = '') {
    await page.goto(path);
    await page.getByRole('combobox', {name:'Warehouse', exact:true}).selectOption({label:`${code} — Count warehouse`});
    await page.getByRole('combobox', {name:'Product', exact:true}).selectOption({label:product});
    await page.getByRole('spinbutton', {name:'Counted quantity', exact:true}).fill(quantity);
    await page.getByRole('textbox', {name:'Reason', exact:true}).fill(reason);
    await page.getByRole('spinbutton', {name:'Average unit cost (INR)', exact:true}).fill(cost);
    await page.getByRole('button', {name:'Review stock adjustment', exact:true}).click();
    await expect(page.getByRole('heading', {name:'Review stock adjustment', exact:true})).toBeVisible();
  }
  await page.goto('/inventory/opening/new/');
  await audit(page, info, 'opening-stock-form');
  await review('/inventory/opening/new/', '12.3456', 'Initial physical count', '2.25');
  const warehouseId = await page.locator('#id_warehouse').inputValue();
  await expect(page.getByText('INR 2.25 (sets the value of all counted stock)', {exact:true})).toBeVisible();
  await expect(page.getByText('+12.3456 pcs', {exact:true})).toBeVisible();
  await audit(page, info, 'opening-stock-review');
  await expect(page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).resolves.toBe(true);
  await page.getByRole('button', {name:'Confirm stock adjustment', exact:true}).click();
  await expect(page.getByRole('heading', {name:/^ADJ-/})).toBeVisible();
  const openingUrl = page.url();
  await audit(page, info, 'opening-stock-detail');
  await review('/inventory/stocktakes/new/', '8', 'Physical recount');
  await expect(page.getByText('-4.3456 pcs', {exact:true})).toBeVisible();
  const competing = await page.context().newPage();
  await competing.goto('/inventory/stocktakes/new/');
  await competing.locator('#id_warehouse').selectOption({label:`${code} — Count warehouse`});
  await competing.locator('#id_item').selectOption({label:product});
  await competing.locator('#id_quantity').fill('9');
  await competing.locator('#id_reason').fill('Another count confirmed first');
  await competing.getByRole('button', {name:'Review stock adjustment', exact:true}).click();
  await competing.getByRole('button', {name:'Confirm stock adjustment', exact:true}).click();
  await expect(competing.getByRole('heading', {name:/^ADJ-/})).toBeVisible();
  await competing.close();
  await page.getByRole('button', {name:'Confirm stock adjustment', exact:true}).click();
  await expect(page.getByRole('alert')).toContainText('Stock changed since review');
  await expect(page.getByRole('button', {name:'Confirm stock adjustment', exact:true})).toHaveCount(0);
  await review('/inventory/stocktakes/new/', '8', 'Physical recount after refresh');
  await audit(page, info, 'stocktake-review');
  await page.screenshot({path:`phase6-artifacts/stocktake-review-${info.project.name}.png`,fullPage:true});
  await page.getByRole('button', {name:'Confirm stock adjustment', exact:true}).click();
  await expect(page.getByRole('heading', {name:/^ADJ-/})).toBeVisible();
  await review('/inventory/stocktakes/new/', '8', 'Count matches', '4.50');
  await expect(page.getByText('No quantity change. Confirmation will retain a record of this count.', {exact:true})).toBeVisible();
  await page.getByRole('button', {name:'Confirm stock adjustment', exact:true}).click();
  await expect(page.getByText(/The count matched the balance/)).toBeVisible();
  await page.goto('/inventory/adjustments/?q='+encodeURIComponent(product));
  await expect(page.getByRole('region', {name:'Stock adjustments table'}).getByRole('row')).toHaveCount(5);
  await audit(page, info, 'stock-adjustment-history');
  await page.goto(openingUrl);
  await expect(page.getByText('12.3456 pcs', {exact:true})).toBeVisible();
  await page.goto('/inventory/?q='+encodeURIComponent(product));
  await expect(page.getByRole('row').filter({hasText:product}).getByRole('cell').nth(1)).toHaveText('8');
  await page.goto('/reports/operations/?warehouse='+warehouseId);
  const valuation = page.getByRole('region', {name:'Current inventory valuation report'});
  const valuedRow = valuation.getByRole('row').filter({hasText:product});
  await expect(valuedRow).toContainText('4.500000');
  await expect(valuedRow).toContainText('36.00');
  await expect(valuedRow).toContainText('Valued');
  await audit(page, info, 'inventory-valuation');
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({path:`phase6-artifacts/inventory-valuation-${info.project.name}.png`,fullPage:true});
  const download = page.waitForEvent('download');
  await page.getByRole('link', {name:'Export inventory valuation CSV', exact:true}).click();
  const csv = await readFile(await (await download).path(), 'utf8');
  expect(csv).toContain('4.500000,36.00,valued');
});

test('owner dispatches partial invoice goods, rejects excess quantities and reverses returned goods', async ({ page }, info) => {
  await login(page);
  const stamp = `${info.project.name}-${Date.now()}`;
  const code = `SEND-${stamp}`.slice(0,32).toUpperCase();
  const product = `Dispatch product ${stamp}`;
  await page.goto('/inventory/warehouses/new/');
  await page.getByRole('textbox', {name:'Code', exact:true}).fill(code);
  await page.getByRole('textbox', {name:'Name', exact:true}).fill('Dispatch warehouse');
  await page.getByRole('button', {name:'Save warehouse', exact:true}).click();
  await page.goto('/catalog/new/');
  await page.getByRole('textbox', {name:'Name', exact:true}).fill(product);
  await page.locator('#id_kind').selectOption('product');
  await page.locator('#id_unit').fill('pcs');
  await page.locator('#id_price').fill('5');
  await page.locator('#id_hsn_sac').fill('8471');
  await page.locator('#id_tax_treatment').selectOption('taxable');
  await page.locator('#id_tax_rate').fill('18');
  await page.getByRole('button', {name:'Save item', exact:true}).click();
  await page.goto('/inventory/opening/new/');
  await page.locator('#id_warehouse').selectOption({label:`${code} — Dispatch warehouse`});
  await page.locator('#id_item').selectOption({label:product});
  await page.locator('#id_quantity').fill('12');
  await page.locator('#id_unit_cost').fill('2');
  const itemId = await page.locator('#id_item').inputValue();
  await page.locator('#id_reason').fill('Physical opening count');
  await page.getByRole('button', {name:'Review stock adjustment', exact:true}).click();
  await page.getByRole('button', {name:'Confirm stock adjustment', exact:true}).click();
  await expect(page.getByRole('heading', {name:/^ADJ-/})).toBeVisible();
  await page.goto('/invoices/new/');
  await page.locator('#invoice-customer-search').fill('Review A customer 000');
  await page.locator('.invoice-extra-details > summary').click();
  await page.locator('#id_buyer_state').selectOption('27');
  await page.locator('#id_place_of_supply').selectOption('27');
  await page.locator('#id_supply_type').selectOption('intra_state');
  await page.locator('#id_delivery_address').fill('Synthetic review delivery address');
  await page.locator('#id_lines-0-item').selectOption({label:product});
  await page.locator('#id_lines-0-quantity').fill('10');
  await page.locator('#id_lines-0-unit_price').fill('5');
  await page.locator('#id_supported_supply').check();
  await page.getByRole('button', {name:'Save draft', exact:true}).click();
  await page.getByRole('button', {name:'Issue invoice', exact:true}).click();
  const invoiceUrl = page.url();
  await audit(page, info, 'invoice-dispatch-progress');
  await page.getByRole('heading', {name:'Stock dispatch', exact:true}).locator('..').screenshot({path:`phase6-artifacts/invoice-dispatch-${info.project.name}.png`});
  const progress = () => page.getByRole('region', {name:'Invoice dispatch progress'}).getByRole('row').filter({hasText:product});
  await expect(progress().getByRole('cell').nth(3)).toHaveText('10');
  await page.getByRole('link', {name:'Dispatch goods', exact:true}).click();
  const createUrl = page.url();
  await audit(page, info, 'dispatch-form');
  await page.locator('#id_warehouse').selectOption({label:`${code} — Dispatch warehouse`});
  await page.locator('#id_reference').fill(`SHIP-1-${stamp}`);
  await page.locator('#id_goods_dispatched').check();
  await page.locator('#id_lines-0-quantity').fill('4');
  await page.getByRole('button', {name:'Post sales dispatch', exact:true}).click();
  await expect(page.getByRole('heading', {name:/^SD-/})).toBeVisible();
  const firstDispatch = page.url();
  await audit(page, info, 'dispatch-detail');
  await page.screenshot({path:`phase6-artifacts/dispatch-detail-${info.project.name}.png`,fullPage:true});
  await page.goto(invoiceUrl);
  await expect(progress().getByRole('cell').nth(2)).toHaveText('4');
  await expect(progress().getByRole('cell').nth(3)).toHaveText('6');
  await page.getByRole('link', {name:'Dispatch goods', exact:true}).click();
  await page.locator('#id_warehouse').selectOption({label:`${code} — Dispatch warehouse`});
  await page.locator('#id_reference').fill(`SHIP-2-${stamp}`);
  await page.locator('#id_goods_dispatched').check();
  await page.locator('#id_lines-0-quantity').fill('7');
  await page.getByRole('button', {name:'Post sales dispatch', exact:true}).click();
  await expect(page.getByRole('alert')).toContainText('remaining uncredited quantity');
  await page.locator('#id_lines-0-quantity').fill('6');
  await page.getByRole('button', {name:'Post sales dispatch', exact:true}).click();
  await expect(page.getByRole('heading', {name:/^SD-/})).toBeVisible();
  await page.goto(invoiceUrl);
  await expect(progress().getByRole('cell').nth(3)).toHaveText('0');
  await expect(page.getByRole('link', {name:'Dispatch goods', exact:true})).toHaveCount(0);
  const marginUrl = '/reports/profitability/?item='+itemId;
  await page.goto(marginUrl);
  await expect(page.getByRole('heading', {name:'Invoice gross margin', exact:true})).toBeVisible();
  const marginRow = () => page.getByRole('region', {name:'Invoice gross margin detail'}).getByRole('row').filter({hasText:product});
  await expect(marginRow()).toContainText('Costed and fully dispatched');
  await expect(marginRow().getByRole('cell').nth(4)).toHaveText('20.00');
  await expect(marginRow().getByRole('cell').nth(5)).toHaveText('30.00');
  await audit(page, info, 'invoice-gross-margin');
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({path:`phase6-artifacts/invoice-gross-margin-${info.project.name}.png`,fullPage:true});
  const marginDownload = page.waitForEvent('download');
  await page.getByRole('link', {name:'Export gross margin CSV', exact:true}).click();
  const marginCsv = await readFile(await (await marginDownload).path(), 'utf8');
  expect(marginCsv).toContain('50.00,10.0000,20.00,30.00,Costed and fully dispatched');
  await page.goto(firstDispatch);
  await page.locator('#id_reason').fill('All four goods physically returned');
  await page.locator('#id_goods_returned').check();
  await page.getByRole('button', {name:'Reverse sales dispatch', exact:true}).click();
  await expect(page.getByRole('status').filter({hasText:/Dispatch reversed .*Reason:/})).toBeVisible();
  await page.goto(invoiceUrl);
  await expect(progress().getByRole('cell').nth(2)).toHaveText('6');
  await expect(progress().getByRole('cell').nth(3)).toHaveText('4');
  await expect(page.getByRole('link', {name:'Dispatch goods', exact:true})).toBeVisible();
  await page.goto(marginUrl);
  await expect(marginRow()).toContainText('Awaiting full dispatch');
  await expect(marginRow().getByRole('cell').nth(4)).toHaveText('12.00');
  await expect(marginRow().getByRole('cell').nth(5)).toHaveText('—');
  await page.goto('/inventory/?q='+encodeURIComponent(product));
  await expect(page.getByRole('row').filter({hasText:product}).getByRole('cell').nth(1)).toHaveText('6');
  await page.goto('/inventory/movements/?q='+encodeURIComponent(product));
  await expect(page.getByRole('cell', {name:'Dispatch reversal', exact:true})).toBeVisible();
  await audit(page, info, 'dispatch-movement-history');
  await page.goto('/inventory/dispatches/?q='+encodeURIComponent(`SHIP-1-${stamp}`));
  await expect(page.getByRole('cell', {name:'Reversed', exact:true})).toBeVisible();
  await audit(page, info, 'sales-dispatch-history');
  await expect(page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).resolves.toBe(true);
  await page.screenshot({path:`phase6-artifacts/sales-dispatch-${info.project.name}.png`,fullPage:true});
  await page.context().clearCookies();
  await login(page, 'viewer@pilot.example.test');
  await page.goto(firstDispatch);
  await expect(page.getByRole('heading', {name:/^SD-/})).toBeVisible();
  await expect(page.getByRole('button', {name:'Reverse sales dispatch', exact:true})).toHaveCount(0);
  expect((await page.goto(createUrl)).status()).toBe(403);
  await page.goto(marginUrl);
  await expect(marginRow()).toContainText('Awaiting full dispatch');
  await expect(page.getByRole('link', {name:'Export gross margin CSV', exact:true})).toHaveCount(0);
  expect((await page.goto('/reports/exports/profitability.csv')).status()).toBe(403);
});

test('member saves dashboard cards and sees the selection after signing in again', async ({ page }, info) => {
  await login(page, 'viewer@pilot.example.test');
  await page.goto('/dashboard/custom/');
  const cards = page.getByRole('region', {name: 'Selected dashboard cards'});
  await page.getByRole('checkbox', {name: 'Sales and receivables', exact: true}).uncheck();
  await page.getByRole('checkbox', {name: 'Low stock', exact: true}).uncheck();
  await page.getByRole('checkbox', {name: 'Invoice gross margin', exact: true}).check();
  await page.getByRole('button', {name: 'Save dashboard', exact: true}).click();
  await expect(cards.getByRole('heading', {name: 'Invoice gross margin'})).toBeVisible();
  await page.context().clearCookies();
  await login(page, 'viewer@pilot.example.test');
  await page.goto('/dashboard/custom/');
  await expect(cards.getByRole('heading', {name: 'Invoice gross margin'})).toBeVisible();
  await expect(cards.getByRole('heading', {name: 'Sales and receivables'})).toHaveCount(0);
  await audit(page, info, 'custom-dashboard');
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.getByRole('checkbox', {name: 'Sales and receivables', exact: true}).check();
  await page.getByRole('checkbox', {name: 'Low stock', exact: true}).check();
  await page.getByRole('checkbox', {name: 'Invoice gross margin', exact: true}).uncheck();
  await page.getByRole('button', {name: 'Save dashboard', exact: true}).click();
  await expect(cards.getByRole('heading', {name: 'Low stock'})).toBeVisible();
});
