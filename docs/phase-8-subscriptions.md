# Phase 8: monthly subscriptions with Razorpay

Current direction (2026-12-06): the owner stopped the pending Test-mode provider
setup and requested Live integration. See [Live billing setup](razorpay-live.md)
for the separate Live catalogue, configuration and technical readiness command.
The Test-mode verification below remains historical evidence and unfinished
provider cases remain unverified.

Status: monthly subscription implementation deployed with billing default off;
paid launch is not approved. Phase 6 external
checks and the consenting Phase 7 cohort remain open. The approved offers are
Basic at ₹299/month and Pro at ₹499/month, each for 12 monthly billing cycles.
Their Test-mode catalogue drafts are visible but have no provider references and
cannot start checkout. Invoice limits remain unlimited for both. Basic has up to 3 internal users and
Owner/Admin roles; Pro has up to 10 users and existing role-based access. Advanced
modules are specified but remain planned until implemented. No provider credentials or live Razorpay plan have
been configured by this implementation.

## Implemented scope

- **Settings → Subscription** shows the active business's plan, provider status,
  current period, verification time and calendar-month invoice usage. Only active
  Owners/Admins can read it; only Owners can initiate checkout.
- A published plan is explicitly monthly, INR, one unit per business, with a price
  in paise, a fixed approved cycle count and an optional monthly invoice limit.
  Publishing verifies the remote plan's interval, currency and price. Create a new
  plan version for changes rather than modifying a subscribed plan.
- Checkout creates a local attempt before contacting Razorpay and sends only an
  internal subscription UUID in notes. It uses Razorpay's hosted authorisation
  URL. Browser query parameters and a completed checkout screen cannot grant access.
- Repeated checkout for an existing, unauthorised subscription reuses its provider
  reference. An ambiguous creation failure retains the local attempt and prevents
  automatic recreation. Recover its verified provider reference explicitly.
- Webhooks verify HMAC-SHA256 over raw bytes, deduplicate by mode/event ID and
  retain a digest plus minimal subscription references. No raw customer/payment
  payload is stored. Acceptance returns 202 after the database write; provider API
  calls happen in the event processor, outside the webhook request.
- Processing and periodic reconciliation fetch authoritative provider state under
  the tenant lock, validate plan/quantity/cycles/internal binding, and atomically
  update state and audit history. An older webhook triggers a fresh fetch instead
  of overwriting state with its old payload. Unbound events remain for review;
  retry ordering rotates them so they do not starve later events.
- Optional invoice enforcement requires a provider-confirmed active period, at
  least one paid cycle, matching mode and a verification no more than 24 hours
  old. It counts issued invoices by the tenant's calendar month, excluding credit/
  debit notes. The tenant lock prevents concurrent issuance from exceeding the
  limit; idempotent retries preserve their original result.
- Existing invoice/PDF access, corrections, payment recording/reversal and exports
  are retained when subscription access lapses. There is no automatic record
  deletion. New-invoice limits remain disabled until explicitly enabled.
- Billing plans, subscriptions and durable events are included in encrypted
  backup/restore manifests. Migrations add tables only.

## Configuration and plan publication

Use separate Test and Live provider configuration. Put secrets in the deployment's
secret manager, not repository files, command arguments, screenshots or chat.

| Variable | Initial value / purpose |
| --- | --- |
| `RAZORPAY_ENABLED` | `false`; enable only for an intentionally configured integration |
| `RAZORPAY_MODE` | `test`; must match API key prefix and the plan's mode |
| `RAZORPAY_KEY_ID` | Matching Razorpay API key identifier |
| `RAZORPAY_KEY_SECRET` | API credential, separate from webhook secret |
| `RAZORPAY_WEBHOOK_SECRETS` | Current secret followed by any temporarily retained rotation secret |
| `SUBSCRIPTIONS_ENFORCED` | `false`; enabling requires configured provider verification |

System checks reject invalid mode, missing credentials when billing is enabled,
and enforcement without configured verification. Configuration checks do not prove
credentials work, webhooks arrive, workers run or payments settle.

Apply migrations, then use the trusted-operator `create_billing_plan` command.
Required arguments are `--actor` (platform administrator UUID), `--code`, `--name`,
`--amount-paise`, `--cycles` and `--razorpay-plan-id`. Optionally set
`--invoice-limit`; omitting it means unlimited invoices. This import command is
for plans already created in Razorpay. The command checks that
the named administrator is active, verified, a superuser and enrolled in MFA;
the operator host itself must already be trusted. This is not an interactive MFA
challenge. Duplicate codes/provider plans are rejected. `--publish` additionally
checks the provider plan. No business member can publish a plan through HTTP.

The product owner approved ₹299/month, 12 monthly cycles and no invoice cap.
Recurring mandate wording, tax treatment, support, refund, trial,
payment-retry and grace policies still need approval and provider testing.
Period-end cancellation was approved on 2026-12-06; its implementation and
operational setup are described below.
There is no trial grant or configurable payment-failure grace period in this slice.

## Create and publish the approved plan

Migration `0004_approved_monthly_plan` creates catalogue code
`monthly-299-inr-v1-test`: ₹299 (29,900 paise), 12 monthly cycles, unlimited
invoices, visible in Test mode, unpublished and unbound. It does not contact
Razorpay or charge anyone. The migration preserves any existing row with that
code and does not overwrite operator changes.

Platform superusers can open **Admin → Billing → Billing plans** after verified
sign-in and recent MFA. Plan fields are read-only. Select exactly one plan, then:

1. Choose **Create the selected monthly plan in Razorpay**. This requires matching
   Test-mode credentials and webhook configuration. Creation records a durable
   attempt before sending the request and validates returned amount, currency,
   interval and internal plan binding. It leaves checkout unpublished.
2. Choose **Verify and publish the selected Razorpay plan**. The provider plan is
   fetched again before publication. Business members cannot use these controls.

Trusted operators can instead run `provision_billing_plan --actor OPERATOR_UUID
--code monthly-299-inr-v1-test`; add `--publish` only when ready for checkout.
After a timeout, do not create a second plan. Find the corresponding plan in the
merchant console and recover it with the same command plus
`--provider-id PROVIDER_PLAN_ID`. Recovery validates the provider's `app_plan`
note against the local plan ID and rechecks its price and interval.

Normal retries reuse the bound provider plan. An uncertain attempt remains blocked
until explicitly recovered. Test-mode provisioning never creates a Live plan;
a separate approved Live plan version and real provider validation are still needed.

## Webhook and worker operation

Configure the matching Razorpay-mode webhook for subscription lifecycle events at
`https://YOUR_HOST/billing/webhooks/razorpay/`. That one endpoint is CSRF-exempt;
the owner's checkout POST remains CSRF-protected. Limit bodies to 64 KiB and retain
old webhook secrets only for the required provider retry window.

Before enabling checkout, configure and observe a worker or scheduler to run:

```bash
python manage.py process_billing_events --limit 50
python manage.py reconcile_billing --limit 50
```

Use a frequency that meets the chosen activation delay and refreshes every active
subscription well before the 24-hour verification bound. Commands process at most
100 records per invocation and print counts, not provider payloads. Monitor command
failures, oldest pending event, oldest subscription verification and unbound
creation attempts. Reconciliation prioritises least-recently-verified records.
A disabled-by-default GitHub Actions scheduler is now included; see the billing
lifecycle setup below. No external worker has been activated by local verification.

For an ambiguous checkout creation, find the corresponding provider subscription
in the authorised merchant console. Verify the single local attempt and its
internal UUID note, then use `reconcile_billing --subscription LOCAL_UUID
--provider-id PROVIDER_SUBSCRIPTION_ID` on the trusted host. The command fetches
and independently validates the provider record before binding/reconciling it.
Never retry creation just because a request timed out. Plan changes, replacement
subscriptions and refunds require a separately approved operator workflow.
Owners can now request period-end cancellation as described below.

## Verification before paid launch

| Check | Required evidence |
| --- | --- |
| Monthly commercial terms | ₹299/month, 12 cycles, unlimited invoices approved; recurring-payment wording still pending |
| Provider sandbox | Real Razorpay Test-mode hosted checkout, authorisation, successful recurring charge and declined payment |
| Webhook operation | Real signature verification, durable acceptance, retry, duplicate handling and observed worker processing |
| Reconciliation | Observed scheduled runs; out-of-order delivery, stale state and missing webhook recovery |
| Failure/cancellation | Approved policy; tested pending/halted/cancelled/completed/expired/paused states and retained data access |
| Isolation and quotas | Owner-only checkout, tenant-safe views, concurrent limits and idempotent invoice retries |
| Operational readiness | Secret rotation, billing alerts, protected restore, support/legal review and prior release gates |

Local mocked-provider tests do not establish any real provider delivery, mandate,
charge, settlement or commercial approval. Keep paid launch open until this
evidence is recorded.

## Provider references

- [Create a subscription](https://razorpay.com/docs/api/payments/subscriptions/create-subscription)
- [Subscription entity and hosted authorisation link](https://razorpay.com/docs/api/payments/subscriptions/entity)
- [Webhook signatures, duplicate IDs and ordering](https://razorpay.com/docs/webhooks/validate-test)

## Local verification — 2026-12-03

The full suite passed 279 backend tests and 92 subtests, with one SDK check skipped.
All 18 billing tests passed again after final input validation. The desktop/mobile
suite passed 13 checks (three viewport-specific skips), including accessibility and
reflow checks for `/billing/`. The empty Subscription page was visually inspected
at desktop and 390px mobile widths. Real logical and encrypted restore checks
passed with nonempty plans, subscriptions and billing events. Ruff, Django checks,
production configuration checks and migration consistency passed.

Provider responses in these tests are synthetic. No Razorpay account, mandate,
subscription, payment, live plan or external worker was created by these checks.


## Release verification — 2026-12-03

Commit `dede666` passed [all CI jobs](https://github.com/amalshaaji/kanakkupro/actions/runs/47069154394)
and is live in Render deploy `dep-dc8iqcuc6qcc73f5tnq0`. Migration application and
pending-migration verification completed. Health and sign-in returned HTTP 200;
Subscription redirected unauthenticated visitors to sign-in. No release errors
were returned in the queried log window. No provider configuration or published
plan was created; billing and enforcement remain off by default.

Authenticated live smoke checks and real Razorpay Test-mode payment/webhook
verification remain pending. See [release evidence](evidence/phase8-razorpay-release-2026-12-03.json).


## Plan setup verification — 2026-12-03

The approved Test catalogue draft and platform plan-provisioning controls passed
288 backend tests and 92 subtests (one SDK check skipped). Nine focused provisioning
tests cover visibility without checkout, operator permissions, duplicate attempts,
ambiguous-response recovery, provider price checks and publication audit history.
Real provider creation and publication remain pending credential configuration.


## Approved plan release — 2026-12-03

Commit `95874fc` passed [CI](https://github.com/amalshaaji/kanakkupro/actions/runs/47073790387)
and is live in deploy `dep-dc8j7oq9lscs738eb3t0`. Migration application and pending-
migration checks completed. Public health checks returned 200; Subscription and
platform plan-management pages redirected unauthenticated access to sign-in. No
errors appeared in the queried release-log window.

The approved ₹299/month catalogue draft is visible in Test mode with 12 cycles
and no invoice limit. No real Razorpay plan was provisioned or published by this
release. Matching provider configuration and actual provider verification remain
required for checkout. See [release evidence](evidence/monthly-plan-release-2026-12-03.json).


## Basic and Pro catalogue — 2026-12-03

The catalogue now has two approved monthly prices: **Basic ₹299** and **Pro ₹499**.
Both retain the earlier 12-cycle duration. The Basic display name replaces Monthly
without changing its ID, provider binding or subscription history. Its internal
code remains `monthly-299-inr-v1-test`; Pro uses `pro-499-inr-v1-test`.

Migration `0005_basic_and_pro_plans` adds the Pro draft idempotently and preserves
existing plan bindings and financial terms. Neither draft is published by this
migration. Provider configuration and verification are still required for payments.
The later plan specification below defines team limits and planned module
differences. The price-only migration does not itself enable those modules.

The two-plan change passed 290 backend tests and 92 subtests (one SDK check
skipped), including preservation of existing provider bindings and prevention of
checkout on the unpublished drafts. Targeted owner-screen accessibility and
reflow checks passed on desktop/mobile (three passed, one viewport-specific skip).


## Basic and Pro entitlements

Both plans preserve existing invoice limits, financial-record access, standard
exports and security audit logging. The approved difference is:

| Area | Basic ₹299/month | Pro ₹499/month | Delivery state |
| --- | --- | --- | --- |
| Internal users | Up to 3, including the owner | Up to 10, including the owner | Backend enforcement implemented; disabled with billing enforcement |
| Roles | Owner/Admin | Existing Owner/Admin/Manager/Staff/Viewer permissions | Implemented for new invitations and plan eligibility; departmental roles planned |
| Finance/invoicing | Existing core workflow | Existing core workflow | Available |
| Inventory, sales orders, purchasing | Core modules planned | All Basic modules when delivered | Planned |
| Procurement/warehouses | — | Approvals, multiple locations, transfers, reorder alerts | Planned |
| Manufacturing/job costing | — | Optional if market-relevant | Planned; optional |
| Approval workflows | Manual outside the app | Purchase, discount, expense and document approvals | Planned |
| Automation | Existing account/team notifications | Recurring documents, reminders and status workflows | Advanced automation planned |
| Reporting | Standard financial/receivables | Custom dashboards, profitability, stock aging and operations | Standard reports available; advanced reports planned |
| Integrations | Essential integrations | Accounting, e-commerce, customer payments, shipping, spreadsheets/BI | Subscription integration implemented; other integrations planned |
| Data access | Standard export | Advanced export, audit explorer, scheduled reports | Existing exports and security audit logging retained for both; advanced tools planned |
| Support | Email | Priority and onboarding assistance | Contact and response policies pending configuration |

The customer comparison displays the same delivery states and does not advertise
planned modules as available. A different price does not enable unimplemented
features. Both plans remain unpublished until provider setup and paid-launch review.

`0006_plan_team_entitlements` adds seat/role configuration;
`0007_basic_pro_team_limits` sets Basic to 3 users/Owner+Admin and Pro to 10 users/
existing roles without changing invoice limits. The import command accepts
`--internal-users` and `--owner-admin-only` for future plan versions.

With `SUBSCRIPTIONS_ENFORCED=true`, invitation creation and acceptance recheck the
current verified subscription. Active memberships and unexpired pending invitations
consume slots, including the owner. Revoking or expiring an invitation frees its
reservation. An inactive membership frees its seat; merely disabling a user's login
does not. Tenant-first locking serializes invitation creation, acceptance and
revocation so concurrent requests cannot overbook seats.

Checkout verifies team fit before creating a provider subscription. Existing team
roles and pending invitations must fit Basic's Owner/Admin policy and the selected
plan's seat count. Over-cap legacy invitations must be revoked or allowed to expire
before acceptance. The migration does not revoke existing members automatically:
review existing teams before enabling enforcement. Financial read/export access and
existing invoice/payment corrections are not gated by the team-seat check.

Verification: 301 backend tests passed, with one SDK skip and 92 passing subtests.
Focused tests covered role denial, expired/revoked reservations, tenant isolation,
acceptance after plan changes, incompatible checkout and concurrent final-seat
allocation. Earlier price-only CI succeeded but was not deployed; this expanded
specification is the release candidate instead.


## Basic/Pro entitlement release — 2026-12-03

Commit `6cc6fc2` passed [all CI checks](https://github.com/amalshaaji/kanakkupro/actions/runs/47078737184)
and is live in Render deploy `dep-dc8jlp2jnfac73e38re0`. Migration application and
pending-migration checks completed. Both health endpoints returned 200, Subscription
redirected unauthenticated access to sign-in, and no errors appeared in the queried
release-log window. Provider configuration and enforcement activation were not
changed. The price-only candidate `97bc66f` was superseded by this release.

The customer comparison distinguishes configured seat/role rules from planned
modules. No inventory, procurement, warehouse or manufacturing capability is
claimed to be implemented by this release. See [release evidence](evidence/basic-pro-entitlements-release-2026-12-03.json).

## Plan choice after login — 2026-12-03

Owners without a subscription now land on `/billing/choose/` after default login
or business setup. Basic (₹299/month) and Pro (₹499/month) display the supplied
tier logos and 12 monthly billing cycles. Explicit safe login destinations remain
supported; non-owner members and owners with current paid access reach the dashboard.

Choosing a plan saves an audited, tenant-scoped preference using migration
`0008_plan_selection`; it does not create a subscription or grant paid access.
The review screen checks team fit and enables Razorpay only for a published plan
in the configured provider mode. Checkout rechecks the saved choice under the
tenant lock. Existing subscriptions retain their original plan. Provider-confirmed
payment remains required for paid access, and billing setup is still pending.

Local verification: 317 backend tests passed, 1 SDK test skipped, and 92 subtests
passed, including financial restore coverage for saved plan choices. Browser checks
passed 15 cases with 3 viewport-specific skips, covering default login, both logos,
choice/review accessibility, mobile reflow and existing invoice journeys. Ruff,
diff whitespace and migration consistency checks passed.

Release: commit `83162d4` passed [CI](https://github.com/amalshaaji/kanakkupro/actions/runs/47083774465)
and is live in Render deploy `dep-dc8k3vnf3r2c73f5i9t0`. Release checks and
migrations completed. Both health endpoints and both tier SVG assets returned 200;
choice/review pages returned 302 for unauthenticated requests. No errors appeared
in the queried release-log window. Provider configuration remains unchanged.

## Deferred to the final payment phase — 2026-12-03

The product owner moved remaining payment integration to the final delivery phase.
Test-mode Subscriptions was enabled in Razorpay; webhook, credentials, publication,
scheduled processing and end-to-end verification remain unverified/incomplete.
No Live activation is recorded. Continue feature expansion under
[Phase 9](phase-9-expansion.md), then resume these checks before charging users.
`BILLING_ONBOARDING_ENABLED` defaults false so default login and business creation
reach the dashboard during expansion. Existing explicit safe login destinations
remain supported. Previously implemented billing code is retained.

## Billing lifecycle and maintenance — 2026-12-06

Payment integration resumed for local development after the expansion release.
Real provider testing remains deferred until the previously shared API secret is
rotated and the webhook secret is configured. Local tests use synthetic responses.

Apply migration `0010_billing_lifecycle` before running the updated web app or
maintenance commands. It adds cancellation timestamps, paid-cycle tracking,
reconciliation attempt times and a per-mode maintenance heartbeat. Existing
subscriptions are refreshed by reconciliation; the migration contacts no provider.
The encrypted restore manifest includes the heartbeat and new billing fields.

### Owner cancellation

An active business Owner can choose **Settings → Subscription → Stop renewals**,
review the paid-period end and confirm via a CSRF-protected POST. The service
rechecks membership, ownership, tenant binding, provider mode and the current paid
period before requesting cancellation. Admins and other roles cannot cancel.

The approved policy stops renewals at the end of the current paid period. Access
remains subject to provider verification and expires at the recorded period end;
reconciliation cannot extend it past the cancellation date. Existing invoices,
PDFs, corrections, recorded payments and exports remain accessible. Cancellation
does not initiate a refund. A final paid cycle completes naturally without sending
a cancellation request; see [Razorpay's cancellation API](https://razorpay.com/docs/api/payments/subscriptions/cancel-subscription/).

The intent and audit event are committed before contacting the provider. A lost,
invalid or uncertain response leaves a visible review state and blocks another
cancellation POST. Reconciliation confirms a provider `cancelled` status. If the
provider still reports `active`, an authorised operator must first verify the
scheduled cancellation and date in the merchant dashboard, then run:

```bash
python manage.py confirm_billing_cancellation --subscription LOCAL_UUID \
  --actor OPERATOR_UUID --provider-confirmed
```

The operator must be active, email-verified, a superuser and enrolled in MFA. This
command records the operator's reviewed evidence and independently refreshes the
provider state and period. It does not send a second cancellation request. A
changed period requires investigation before confirmation.

### Scheduler setup

`.github/workflows/billing.yml` runs every 15 minutes on `main` only when repository
variable `BILLING_JOBS_ENABLED=true`. It uses the GitHub environment `billing`.
Configure its protection rules and these secrets/variables before activation:

| Setting | Purpose |
| --- | --- |
| Secret `BILLING_DATABASE_URL` | Direct PostgreSQL endpoint with TLS; pooled URLs are rejected |
| Secret `BILLING_DJANGO_SECRET_KEY` | Separate generated key, at least 50 characters |
| Secrets `BILLING_RAZORPAY_KEY_ID`, `BILLING_RAZORPAY_KEY_SECRET` | Rotated credentials for the selected mode |
| Secret `BILLING_RAZORPAY_WEBHOOK_SECRETS` | Comma-separated current/rotation webhook secrets |
| Variable `BILLING_MODE` | Defaults to `test`; match the web app and plans |
| Variable `BILLING_STANDARD_ENABLED` | Defaults to `false`; enable one-time order reconciliation when configured |

The headless settings module `config.settings.billing_worker` is for management
commands only. Never use it to serve HTTP. The job verifies configuration and
migration state, runs maintenance with a limit of 25 records per category, then
checks freshness. Webhook events, subscriptions and unpaid bound one-time orders
rotate by their last attempt so a failing record cannot block the whole queue.
A per-mode PostgreSQL session advisory lock rejects overlapping maintenance runs,
including runs outside GitHub Actions. Manual commands use the same logic:

```bash
python manage.py run_billing_maintenance --limit 25
python manage.py check_billing_health --max-age-minutes 60
```

Use the same mode/credentials as the web application. Size the batch and frequency
for the entire catalogue of subscriptions and unpaid orders; historical terminal
subscriptions are also refreshed. A batch of 25 every 15 minutes processes at most
100 records of each category per hour. Keep successful subscription verification
well inside the 24-hour access bound and monitor backlog as usage grows. GitHub
schedules can be delayed; the configured interval is not an activation guarantee.

Maintenance failures return a nonzero exit code. The health command prints only
aggregate counts and issue names for stale/incomplete maintenance, old pending
events, stale subscriptions/orders, unbound creation attempts, uncertain
cancellations and cancellation dates passed while still active. It also returns
nonzero on unhealthy state.

The availability workflow now has a separate `billing-freshness` job, gated by the
same repository variable `BILLING_JOBS_ENABLED`. It reads Actions metadata with
`actions: read`; it needs no database or Razorpay secrets. Both processing and the
health check must have succeeded in the same job of the current run attempt on
`main`, within 60 minutes of processing start. Skipped/failed steps and merely
successful setup jobs do not count. Missing evidence or API errors fail the check.
Manual runs can establish freshness; its output identifies them separately from
scheduled runs.

Configure GitHub Actions failure notifications and demonstrate alert receipt before
activation. The worker's dummy email backend does not send alerts. Both workflows
still depend on GitHub Actions, so this cannot detect a complete GitHub scheduler
outage; retain an external monitor for that failure. These scheduling limits are
documented in [GitHub's schedule reference](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule).

The same read-only check can run from an independent trusted monitor with a
read-only Actions token for a private repository:

```bash
GITHUB_REPOSITORY=amalshaaji/kanakkupro python -m scripts.check_billing_freshness
```

Supply `GITHUB_TOKEN` through the monitor's secret manager when required. Do not
put its value on the command line. Use the
[Test-mode acceptance checklist](billing-test-acceptance.md) after credential rotation.

One-time captured-payment recovery is documented in the
[Standard Checkout guide](razorpay-standard-checkout.md). No provider credentials,
external schedules, plan publication or enforcement were activated by this change.

### Local verification

The full PostgreSQL suite passed **453 tests and 160 subtests**, including logical
and encrypted restoration of nonempty billing history. One optional boto3 SDK
check was skipped; the backup workflow installs that SDK. Desktop/mobile browser
checks passed **37 cases**, with three viewport-specific skips. All four billing
journeys passed again after rebuilding CSS, including accessibility and reflow
checks. Cancellation screens were visually inspected at 1440px and 390px.

Ruff, Django checks, migration consistency/applied-schema checks, the frontend
build, production configuration and worker configuration checks passed. The
synthetic four-client HTTP/PDF benchmark preserved financial totals and denied
cross-tenant invoice access. These results verify local behavior only. Real
provider charges, delivery, cancellation and scheduler operation remain pending.
See [verification evidence](evidence/billing-lifecycle-local-2026-12-06.json).

### Deployed lifecycle release verification

Commit `485b94d18afb4d1730689b5f880ea769f55726bf` passed
[all CI jobs](https://github.com/amalshaaji/kanakkupro/actions/runs/47630101040)
and is live in Render deploy `dep-dcai4f40916s73dm4fbg`. Release logs confirm
checks, migration application, cache-table setup and pending-migration verification
completed. Public liveness, readiness and sign-in returned 200; Subscription and
its cancellation review redirected anonymous visitors to sign-in. No error-level
entries were returned in the queried release window. These checks made no provider
requests or production writes.

The separate availability freshness monitor and Test-mode acceptance checklist
were added locally after that release. Forty-eight focused billing/backup-monitor
tests passed, alongside Ruff, Django checks, workflow YAML parsing and local
documentation-link checks. A read-only check against Actions correctly returned
`no_verified_maintenance`; no successful billing maintenance run is yet evidenced.
Real provider testing and scheduler activation remain deferred by the user's
2026-12-06 decision pending credential rotation. See
[release and readiness evidence](evidence/billing-readiness-2026-12-06.json).
