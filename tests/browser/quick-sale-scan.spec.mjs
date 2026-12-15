import { readFile } from 'node:fs/promises';
import { expect, test } from '@playwright/test';

test('scanning an exact SKU adds a unit without submitting the sale', async ({ page }) => {
  const script = await readFile(new URL('../../static/js/quick-sale.js', import.meta.url), 'utf8');
  await page.route('**/__scan_sale', route => route.fulfill({
    contentType: 'text/html',
    body: `<form data-quick-sale>
      <input type="hidden" name="cart"><input name="customer" value="customer">
      <input id="quick-sale-search" aria-label="Search items or scan an SKU">
      <p id="quick-sale-scan-status" role="status"></p>
      <button type="button" data-sale-item data-id="bolt" data-name="Bolt"
        data-sku="ABC-1" data-price="10" data-rate="0">Bolt</button>
      <div id="quick-sale-cart"></div>
      <span id="quick-sale-count"></span><span id="quick-sale-subtotal"></span>
      <span id="quick-sale-tax"></span><span id="quick-sale-total"></span>
      <button id="quick-sale-submit">Complete sale</button>
    </form>`,
  }));
  await page.goto('/__scan_sale');
  await page.addScriptTag({ content: script });
  const search = page.getByRole('textbox', { name: 'Search items or scan an SKU' });
  await search.fill('ABC');
  await search.press('Enter');
  await expect(page.getByRole('status')).toContainText('No exact SKU match');
  for (const code of ['ABC-1', 'abc-1']) {
    await search.fill(code);
    await search.press('Enter');
  }
  await expect(page.getByRole('spinbutton', { name: 'Quantity for Bolt' })).toHaveValue('2');
  await expect(page).toHaveURL(/__scan_sale$/);
});
