import { readFile } from 'node:fs/promises';
import { test, expect } from '@playwright/test';

// Exercise our checkout controller without contacting Razorpay or creating payments.
test.beforeEach(async ({ page }) => {
  const script = await readFile(new URL('../../static/js/standard-checkout.js', import.meta.url), 'utf8');
  await page.route('**/__checkout_harness', route => route.fulfill({contentType:'text/html', body:`
    <form id="standard-checkout" data-create-url="/api/create-order" data-verify-url="/api/verify-payment">
      <input name="csrfmiddlewaretoken" value="synthetic-csrf" type="hidden">
      <button id="standard-pay" type="submit">Pay with Razorpay</button>
      <button id="standard-verify" type="button" hidden>Retry payment verification</button>
    </form><p id="standard-message" role="status"></p>
    <script id="standard-config" type="application/json">{"key":"rzp_test_Synthetic","name":"KanakkuPro","storage_key":"test-attempt"}</script>
  `}));
  await page.goto('/__checkout_harness');
  await page.evaluate(() => {
    window.Razorpay = class {
      constructor(options) { this.options = options; }
      on(name, handler) { this.failed = handler; }
      open() {
        if (window.checkoutMode === 'dismiss') this.options.modal.ondismiss();
        else if (window.checkoutMode === 'failed') this.failed({});
        else this.options.handler({razorpay_payment_id:'pay_Synthetic', razorpay_order_id:this.options.order_id, razorpay_signature:'0'.repeat(64)});
      }
    };
  });
  await page.addScriptTag({content:script});
  await page.route('**/api/create-order', route => route.fulfill({json:{order_id:'order_Synthetic',amount:29900,currency:'INR'}}));
});

test('dismissal and failure reuse the existing checkout attempt', async ({ page }) => {
  const attempts = [];
  await page.route('**/api/create-order', route => {
    expect(route.request().headers()['x-csrftoken']).toBe('synthetic-csrf');
    const body = route.request().postDataJSON();
    expect(body.amount).toBeUndefined();
    attempts.push(body.attempt_id);
    return route.fulfill({json:{order_id:'order_Synthetic',amount:29900,currency:'INR'}});
  });
  for (const mode of ['dismiss','failed']) {
    await page.evaluate(value => window.checkoutMode = value, mode);
    await page.getByRole('button',{name:'Pay with Razorpay',exact:true}).click();
    await expect(page.getByRole('status')).toContainText(mode === 'dismiss' ? 'Checkout closed' : 'Payment failed');
    await expect(page.getByRole('button',{name:'Pay with Razorpay',exact:true})).toBeEnabled();
  }
  expect(attempts).toHaveLength(2);
  expect(attempts[0]).toBe(attempts[1]);
});

test('verification failures retry verification without another charge', async ({ page }) => {
  let requests = 0;
  await page.route('**/api/verify-payment', route => {
    requests++;
    expect(route.request().postDataJSON().razorpay_order_id).toBe('order_Synthetic');
    return route.fulfill(requests === 1
      ? {status:500,json:{error:'Verification unavailable'}}
      : {json:{success:true,paid:true}});
  });
  await page.getByRole('button',{name:'Pay with Razorpay',exact:true}).click();
  await expect(page.getByRole('status')).toContainText('Do not pay again');
  await expect(page.getByRole('button',{name:'Pay with Razorpay',exact:true})).toBeDisabled();
  await page.getByRole('button',{name:'Retry payment verification'}).click();
  await expect(page.getByRole('status')).toContainText('Payment verified and captured');
  await expect(page.getByRole('button',{name:'Retry payment verification'})).toBeHidden();
});
