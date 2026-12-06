# Razorpay Standard Web Checkout

This Django integration adds one-time Orders-based payments alongside the existing
recurring subscription flow. A one-time payment is recorded separately and does
not activate subscription access or recurring billing. The selected Basic or Pro
catalogue supplies the price; the browser cannot choose a cheaper amount.
For Live mode, the selected plan must also be published. Visible unpublished Live
drafts cannot render a payment checkout or create an order. See
[Live setup](razorpay-live.md) for credentials, publication and maintenance.

## Local setup

Dependencies are included in the runtime and development lock files. Install with
`python -m pip install -r requirements.lock`. The root `.env` is ignored by Git
and loaded without overriding deployment environment variables. Configure:

```dotenv
RAZORPAY_STANDARD_ENABLED=true
RAZORPAY_MODE=test
RAZORPAY_KEY_ID=your_test_key_id
RAZORPAY_KEY_SECRET=your_test_key_secret
```

The supplied credentials were saved only in the local ignored `.env` with mode
0600. Rotate the secret shared in chat before further use. Deployment credentials
belong in Render Environment settings, not source control. Standard Checkout does
not require subscription webhook secrets; existing subscription controls retain
their own configuration and remain independent.

Apply `python manage.py migrate`, then start `python manage.py runserver` with a
local PostgreSQL `DATABASE_URL`. Sign in as a business owner, choose a plan at
`/billing/choose/`, and follow **One-time payment with Razorpay** from its review
screen, or open `/billing/standard/`. Click **Pay with Razorpay** to open the
provider modal. Only the public key ID is sent to the browser.

## API

Both endpoints require an authenticated active business owner and a CSRF token.
They accept JSON POST bodies. GET returns 405. Missing authentication returns 401;
invalid permissions return 403. CSRF rejection can precede authentication.

`POST /api/create-order`: send `{"attempt_id":"CLIENT_GENERATED_UUID"}`. The
server creates a durable checkout attempt, then calls Razorpay's Orders API with
its catalogue amount, INR currency and UUID receipt. Optional `amount` and
`currency` fields must exactly match the catalogue. Amounts below 100 paise are
rejected. Response: `{"order_id":"order_...","amount":29900,"currency":"INR"}`.
The same UUID reuses an existing order. A timed-out/uncertain attempt returns 409
on retry and requires operator review; do not submit a new attempt blindly.

`POST /api/verify-payment`: send `razorpay_order_id`, `razorpay_payment_id` and
`razorpay_signature`. HMAC-SHA256 uses the stored order ID and secret, compared in
constant time. Unknown/foreign orders, missing fields, mismatched signatures and
mismatched provider payment details return 400. A valid signature is followed by
a provider fetch checking payment/order IDs, amount and currency. The response
is `{"success":true,"paid":true}` only when capture is confirmed; authorized
payments return `paid:false` and can be checked again. Successful captured replays
are idempotent. The database records the payment and audit event atomically.
Provider authentication failures return 401; other provider errors return a
sanitized 500 response. Requests have a ten-second timeout and no automatic
creation retries or redirects.

## Verification and manual steps

Local verification: 329 backend tests, one SDK skip and 92 subtests passed, including
audit-failure rollback and financial restore coverage. Desktop (1440px) and mobile (390px) checks used a mocked
Razorpay script/API and passed dismissal, payment failure, verification retry,
success and layout checks. No actual provider payment was made. Django checks,
migration consistency, Ruff and tracked-file credential scans passed.
Four repeatable mocked controller checks also pass across the desktop and mobile
Playwright projects in `tests/browser/standard.spec.mjs`.
The combined browser suite passed 19 cases with 3 viewport-specific skips.

Files added: `apps/billing/standard.py`, `apps/billing/test_standard.py`,
`apps/billing/migrations/0009_checkoutorder.py`, `templates/billing/standard.html`,
`static/js/standard-checkout.js`, `tests/browser/standard.spec.mjs`, and this guide.
Files updated: billing models, URLs and review view/template; root URL routes and
base settings; `.env.example`; requirements and both lock files; financial restore
manifest and tests. `.gitignore` already excluded `.env`, so no change was needed.

Configure payment capture in the merchant dashboard and complete a real Test-mode
end-to-end check after rotating the exposed credentials. Test the returned capture
status and database row, not only the browser success message. No Live-mode keys,
real charges, subscription plan publication or entitlement activation are included.
Unattended confirmation is now included in `run_billing_maintenance` when
`RAZORPAY_STANDARD_ENABLED=true`. It checks the stored order receipt, amount,
currency and captured payment against provider state, then records payment and
audit history atomically. Recovery does not claim that a browser signature was
received and does not activate a recurring subscription. The webhook continues
to process subscriptions only.

An uncertain creation with no provider order reference requires explicit operator
recovery. Find the matching UUID receipt in the merchant dashboard, then run:

```bash
python manage.py reconcile_checkout_orders --order LOCAL_ORDER_UUID \
  --provider-id PROVIDER_ORDER_ID --actor OPERATOR_UUID
```

The actor must be active, email-verified, a superuser and enrolled in MFA. The
command verifies provider binding before storing the reference. A mismatched,
uncaptured or ambiguous payment never becomes paid automatically. Configure and
observe the [billing scheduler](phase-8-subscriptions.md#billing-lifecycle-and-maintenance--2026-12-06)
before relying on unattended recovery.

Reference: [Razorpay Standard Checkout integration](https://razorpay.com/docs/payments/payment-gateway/web-integration/standard/integration-steps/).
