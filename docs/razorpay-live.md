# Razorpay Live billing

The product owner requested Live integration on 2026-12-06 and stopped the pending
Test-mode provider setup. Live payments use the existing server-owned checkout,
signature verification, captured-payment checks, durable subscription webhooks,
reconciliation and period-end cancellation. There is no client-side success grant.

## Live catalogue

Migration `0011_approved_live_plans` adds separate, visible, unpublished drafts:

| Plan code | Monthly price | Cycles | Internal users | Roles |
| --- | --- | --- | --- | --- |
| `basic-299-inr-v1-live` | ₹299 | 12 | 3, including Owner | Owner/Admin |
| `pro-499-inr-v1-live` | ₹499 | 12 | 10, including Owner | Existing roles |

Both have unlimited invoices. The migration contacts no provider, creates no
mandate or charge, and preserves existing operator changes on a repeat run. Live
drafts have no provider reference. Test provider IDs, plan selections, subscription
records and payments are never relabelled as Live transactions.

Visible drafts may be selected and reviewed, but both recurring checkout and
one-time Live checkout require publication. A one-time capture remains a separate
payment record and does not activate a recurring subscription.

## Configuration and activation

Use the intended production environment and merchant account. Store credentials
in the secret manager; never paste their values into chat or source control.
The production example now targets Live mode with payment switches initially off.

1. In Razorpay **Live Mode**, obtain a matching Live API key ID and secret. The key
   starts with `rzp_live_`. Test keys cannot authenticate Live requests. Configure
   a Live subscription webhook for the deployed endpoint
   `/billing/webhooks/razorpay/` with its own strong secret and the subscription
   lifecycle events. Use the same secret in the web application. Stop the old Test
   webhook from sending events to this endpoint once the application serves Live.
2. Apply migrations through the normal release. Configure `RAZORPAY_MODE=live`,
   `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET` and `RAZORPAY_WEBHOOK_SECRETS`, then
   enable `RAZORPAY_ENABLED=true`. Leave `SUBSCRIPTIONS_ENFORCED=false` and
   `BILLING_ONBOARDING_ENABLED=false` during setup. Leave
   `RAZORPAY_STANDARD_ENABLED=false` unless one-time payments are intended.
3. A verified platform superuser with MFA provisions and publishes each Live plan
   using the existing admin actions, or these trusted-host commands:

   ```bash
   python manage.py provision_billing_plan --actor OPERATOR_UUID \
     --code basic-299-inr-v1-live --publish
   python manage.py provision_billing_plan --actor OPERATOR_UUID \
     --code pro-499-inr-v1-live --publish
   ```

   Publication fetches and validates the provider's monthly interval, price and
   currency. An uncertain creation remains blocked until the existing recovery
   workflow verifies its provider reference; do not create another plan blindly.
4. Configure the billing workflow's secrets with the same Live credentials and
   set repository variable `BILLING_MODE=live`. Provide the matching direct TLS
   database URL and separate Django key. Enable `BILLING_JOBS_ENABLED=true`, run
   maintenance, and observe a scheduled run and alert delivery as described in the
   [billing operations guide](phase-8-subscriptions.md#scheduler-setup).
5. Run the read-only technical check on the trusted host:

   ```bash
   python manage.py check_live_billing
   ```

   It requires Live configuration, both published Live catalogue plans, fresh
   provider verification of their prices/intervals and healthy Live maintenance.
   Provider requests are GETs only. The JSON contains counts and issue names,
   never keys, secrets, customer data or raw provider responses. Incomplete setup
   returns nonzero. A Test heartbeat or Test plan cannot satisfy this check.
6. Once the account and release requirements are satisfied, enable optional
   onboarding/enforcement explicitly. Existing businesses with a Test subscription
   record require operator review; the application will not overwrite that record
   or silently transfer its authorisation. A saved Test plan choice without a
   subscription can be replaced by choosing a Live plan in the app.

The readiness command confirms technical state at its check time. It does not
prove merchant activation, webhook delivery, settlement, customer mandate consent,
alert receipt, commercial terms or completion of prior release gates. A real
customer authorises their payment through Razorpay; setup commands never charge
on their behalf.

Latest production-host readiness check on 2026-12-06 returned `ready: false`:
Live subscription configuration is incomplete, no Live plans are published
(0 of 2 required), and maintenance is stale. The check made no provider writes.
See [AWS-host evidence](evidence/live-billing-readiness-aws-2026-12-06.json).

Razorpay's [Standard Checkout go-live instructions](https://razorpay.com/docs/payments/payment-gateway/web-integration/standard/integration-steps/#3-go-live-checklist)
and [subscription go-live instructions](https://razorpay.com/docs/payments/subscriptions/integration-guide/#3-follow-go-live-checklist)
require Live credentials and describe their recommended provider testing. The
uncompleted Test-mode provider cases remain unverified after the owner's scope
change; local automated tests do not establish real payment or settlement success.

## Failure and recovery

Wrong-mode keys fail Django configuration checks for both recurring and one-time
checkout. Missing/unpublished Live plans cannot create orders or subscriptions.
Provider authentication errors remain sanitised. Maintain the existing
[webhook/reconciliation](phase-8-subscriptions.md) and
[one-time recovery](razorpay-standard-checkout.md) procedures in Live mode.

To pause new checkout during an incident, disable the relevant checkout flag and
redeploy. Preserve the Live webhook/maintenance path needed for existing customer
subscriptions; disabling an application flag does not cancel a provider mandate.
Continue using reviewed period-end cancellation for existing customers.

## Local verification — 2026-12-06

The full suite passed 490 backend tests and 160 subtests, including logical and
encrypted restore checks; one optional boto3 SDK test was skipped. All 106 focused
billing tests passed, including Live provisioning, checkout, wrong-mode rejection,
webhook secret separation and read-only preflight behavior. Provider responses
were synthetic; these runs made no real charges.

Ruff, migration consistency, Django and synthetic production configuration checks,
frontend build, documentation links and diff whitespace passed. The additive
migration applied successfully to the disposable review database. Preflight there
correctly returned nonzero for missing configuration, unpublished Live plans and
absent Live maintenance. These changes were subsequently released as recorded
below; provider publication, webhook delivery and settlement remain unverified.
See [local verification evidence](evidence/live-billing-local-2026-12-06.json).

## Release verification — 2026-12-06

Commit `6b0f2ec737008312254a743c196953b6b24622b1` passed
[all CI jobs](https://github.com/amalshaaji/kanakkupro/actions/runs/47634483617):
backend checks, native build and desktop/mobile pilot review. Render configuration
deploy `dep-dcaisat3rvls73a1499g` is live with that commit. Release logs confirm
checks, migration application, cache-table setup and pending-migration verification
completed; the queried error-log window returned no entries.

The initial public requests timed out. On retry, liveness, readiness and sign-in
returned HTTP 200; plan selection and cancellation redirected anonymous users to
sign-in. These requests verify public availability and authentication redirects,
not authenticated checkout or provider delivery.

Payment activation remains incomplete. Rotate the secret previously shared in
chat, configure the matching Live webhook privately, publish and verify the Live
plans, then configure and observe Live maintenance before running
`check_live_billing`. This release verification made no provider writes, mandates
or charges. See [release evidence](evidence/live-billing-release-2026-12-06.json).
