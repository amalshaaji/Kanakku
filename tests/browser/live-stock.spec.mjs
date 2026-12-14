import { readFile } from 'node:fs/promises';
import { expect, test } from '@playwright/test';

test('billing picker shows current stock when an older event reports zero', async ({ page }) => {
  const script = await readFile(new URL('../../static/js/live-updates.js', import.meta.url), 'utf8');
  await page.route('**/__stock_picker', route => route.fulfill({
    contentType: 'text/html',
    body: '<div id="kanakku-live-config" data-endpoint="/__stock_events"></div>' +
      '<div><select data-live-stock-picker aria-label="Item"><option value="item">Product</option></select></div>',
  }));
  await page.route('**/__stock_events?*', route => route.fulfill({
    json: {
      cursor: 1,
      stock: { item: { warehouse: { quantity: '3.0000' } } },
      events: [{
        kind: 'inventory.stock_changed',
        object_id: 'item',
        payload: { warehouse: 'warehouse', quantity: '0.0000' },
      }],
    },
  }));
  await page.goto('/__stock_picker');
  await page.addScriptTag({ content: script });
  await expect(page.getByText('In stock · 3')).toBeVisible();
  await expect(page.getByText('Out of stock')).toHaveCount(0);
});
