# Phase 7 pilot preparation

Authentication update, 2026-12-08: authenticator-app support was removed locally
at the owner's request. Historical MFA checks below describe earlier releases;
see [current security behavior](production-security.md) for the replacement
verified-email and password access controls. Hosted rollout is separate.

Status: pilot preparation tooling is implemented; pilot admission is blocked by the unchecked Phase 6 gates below. The production app now runs on AWS, but a live host alone does not demonstrate pilot readiness.

## Current handoff - December 11, 2026

The [Phase 6 recheck](phase-6-verification.md#current-verification---december-11-2026)
passed 543 backend tests, 196 subtests, 39 desktop/mobile browser cases, real local
logical/encrypted restores, dependency audits and anonymous AWS health/security
checks. Scheduled backup freshness was verified. This does not close the external
gates or admit a business. Host verification awaits renewal of the expired AWS
operator session; email placement/acceptance, alert receipt, full service
recovery, authenticated AWS performance, manual accessibility and operator
decisions remain outstanding. The records below are historical evidence where
dated; use the December 8 security policy for current admin behavior.

## AWS production status — 2026-12-06

`kanakku.online` and `www.kanakku.online` point to the AWS Lightsail host;
verified HTTPS checks returned 200 for the home, login, liveness and readiness
routes, and `www` redirects to the apex. The app container is healthy and
database readiness passed. Render remains suspended. An authenticated production
journey, deployed MFA enrollment/recovery and representative signed-in latency
have not been verified. See [AWS migration](aws-migration.md) for deployment
details.

Phase 7 execution preparation started on December 2, 2026. Use the
[pilot execution kit](phase-7-pilot-execution.md) for the launch record, cohort
tracker, supervised onboarding, measurements and closeout decision. Candidate
slots remain empty until businesses consent and an operator approves admission.

See [Phase 6 verification](phase-6-verification.md) for the isolated HTTP workload,
browser acceptance evidence, safe runtime-alert implementation and remaining
deployment decisions. These checks do not substitute for live provider evidence.

The PRD numbering is authoritative: Phase 6 hardening, Phase 7 pilot, Phase 8 paid SaaS, Phase 9 expansion. Do not start subscription billing or claim the pilot is complete as a substitute for release verification.

## Latest verification — 2026-12-02

Local verification now passes 256 backend tests (including financial and encrypted
restore), 92 subtests and 13 desktop/mobile browser checks. One backend SDK check
and three viewport-specific browser checks were skipped. The password-reset link
clickable-area fix and MFA recovery tests remain local and undeployed.

The Render and scheduled-backup results below are historical checks from
November/December 2026, not proof of AWS-host or provider recovery. Public request
timeouts, provider recovery, dependable inbox delivery, deployed MFA, manual
accessibility and operator policy decisions remain open. See [latest historical
verification](phase-6-verification.md#live-operations-recheck--2026-12-02) and
the current [AWS migration status](aws-migration.md).

## Phase 6 gate register

| Gate | Evidence / current state | Required next action |
| --- | --- | --- |
| Email outage handling | SMTP failures produce a private 503 recovery page. Historical reset and Viewer-invitation emails reached Gmail Spam on 2026-11-29. The AWS-host read-only transport probe authenticated successfully after authorizing `3.24.79.35/32` in Brevo. All seven DNS records for `mail.kanakku.online` matched; Brevo verified `KanakkuPro <notifications@mail.kanakku.online>`, and AWS now uses it as `DEFAULT_FROM_EMAIL`. The app returned to healthy after restart. No email was sent; placement and invitation acceptance remain unverified. See [AWS SMTP evidence](evidence/aws-smtp-transport-2026-12-06.json) and [historical delivery evidence](evidence/phase6-email-delivery-2026-11-29.json) | Authorize one test recipient, check inbox placement, and verify invitation acceptance |
| Financial reporting | Dated issued documents, customer sales, receipts, reversals, bounded pages and role-protected CSV. [CI run 38](https://github.com/amalshaaji/kanakkupro/actions/runs/46025851685) passed the synthetic owner-to-payment/PDF journey, viewer denial and foreign-tenant denial on desktop and mobile | Reconcile each consenting pilot business's actual onboarding workflow after admission |
| Availability monitoring | On 2026-12-06, [manual Actions run 47671003266](https://github.com/amalshaaji/kanakkupro/actions/runs/47671003266) passed public AWS readiness and backup freshness. The repository `SERVICE_URL` variable is `https://kanakku.online`; billing freshness was skipped because billing monitoring is disabled. The workflow fallback now also targets AWS | Verify failure and missing-backup notifications reach the operator, and configure independent monitoring; GitHub scheduling is best-effort |
| External error alerts | Payload-free runtime email alerts are enabled. The approved probe arrived in Gmail at 15:39:09 UTC on 2026-11-27 and matched the Render log request ID. Gmail placed it in Spam | Resolve dependable inbox placement; retain independent availability monitoring |
| Protected backup coverage | Live Neon Free coverage is 6 hours; the isolated point-in-time drill matched all 19 checked tables. See [drill evidence](recovery-drill-2026-11-26.md); financial tables were empty. The operator approved the transfer and confirmed separate key custody. Backups are enabled; [manual run 10](https://github.com/amalshaaji/kanakkupro/actions/runs/46057506524) verified encrypted upload, version, SHA-256 readback and 30-day COMPLIANCE retention. On 2026-11-28 the exact object passed strict local logical-archive recovery including the genuine Neon JWT extension, with no omissions. All 18 model digests matched the earlier restore, with 44 applied migrations and ten financial/audit guards; financial tables were empty. A [later scheduled upload](https://github.com/amalshaaji/kanakkupro/actions/runs/46134688009) also passed, verified on 2026-11-29. See [recovery limits](encrypted-backups.md) | Verify provider configuration, application/MFA secrets and incident-to-service recovery; measure end-to-end RPO/RTO |
| Performance | Five warm Neon round trips averaged about 187 ms. On 2026-12-06, three anonymous GETs per public route returned 200 for home/login/health and 302 for the signed-in Inventory page; medians ranged 0.89–1.32 s, with readiness max 2.55 s. These end-to-end timings include client/network/TLS and are not authenticated workload or cold-start measurements. See [round-trip evidence](evidence/aws-db-roundtrip-2026-12-06.json) and [anonymous latency evidence](evidence/aws-anonymous-latency-2026-12-06.json) | Measure authenticated AWS latency and cold starts with representative tenant data; confirm the selected host meets the approved pilot target |
| Security / access | Production configuration and tenant/permission tests are implemented; December 11 anonymous AWS checks confirmed login security headers and private no-store caching. Authenticator support was removed locally at the owner's request on December 8; see [current controls](production-security.md). | Verify the exact hosted release, password sign-in, verified-email/staff/superuser restrictions, email recovery, privileged auditing and least-privilege database/operator access; rotate any exposed credentials |
| Accessibility / support / privacy | CI desktop/mobile scans and keyboard journeys passed after contrast, skip-target and scroll-region fixes. The live AWS page was rechecked at 320, 640 and 1024 CSS px after commit `a017599`; “Sign up” is present at 320 px and all three widths have no horizontal overflow. See [mobile review evidence](evidence/aws-mobile-header-review-2026-12-06.json). Screen-reader/device/zoom review and operator approvals remain open | Complete screen-reader, zoom and physical-device review; approve support, incident, retention/deletion, privacy and terms procedures |

## Pilot guide in the app

Owners and Admins can open **Settings → Pilot guide** (`/dashboard/pilot/`) or follow the dashboard banner. Other roles and revoked memberships cannot read or change this business's pilot records.

- Seven setup checks read the current business records: verified account, seller settings, customer, catalog item, issued invoice, unreversed payment, and a fully paid invoice.
- Five manual checks record the reviewing user and time for verification/reset/invitation delivery, PDF review, and financial reconciliation. These are business attestations, not automatic email probes or operator admission approval.
- Feedback records issue/idea, severity, optional support reference, and Open/Investigating/Resolved status. Feedback is visible to this business's Owners/Admins; no external support notification is sent automatically. Checklist and feedback changes write audit events without copying feedback text into audit metadata.
- Owners/Admins can record setup completion after account verification, seller settings, a customer and a catalog item are present, before the first invoice is issued. Its server timestamp cannot be restarted or backdated. The first invoice's elapsed time is then compared with the five-minute-after-setup target. Existing businesses without a setup milestone show that this measure is unavailable; business-creation timing remains separately labelled.
- Owners/Admins can record an onboarding review once every business check is complete and no high-priority issues remain. The saved reviewer/time is historical: later incomplete checks or new issues show a warning. It does not grant operator admission or approve expansion.
- All three pilot tables are included in the restore manifest. Apply `tenants.0005_pilot_onboarding` before using milestones. The additive migration creates the onboarding table and its timestamp/reviewer constraints; it does not change financial records or invent milestones for existing businesses.

This feature does not enroll businesses, contact customers, approve a pilot cohort, bypass verification, or certify that Phase 6 has passed. Recruiting and admitting 3–5 consenting businesses remains an operator task after the release gates pass.

## Operator verification commands

Run these only on a trusted operator host with the deployment environment loaded privately. Do not pass connection strings or passwords as command arguments or paste their values into chat.

```bash
python manage.py check_email_transport
python manage.py pilot_status --tenant TENANT_UUID --reviewer OWNER_OR_ADMIN_USER_UUID
```

`check_email_transport` opens a TLS-protected SMTP connection, authenticates, and closes it without sending any message. Its JSON output distinguishes authentication rejection from connection/TLS failure without provider response text. Successful authentication does not prove sender authorization or delivery to an inbox.

`pilot_status` reads only the explicitly selected business and requires an active Owner/Admin reviewer. It emits progress counts and outstanding operator evidence, without email addresses or feedback text. It never approves admission or changes check marks.

The HTTP acceptance tests in `apps/dashboard/test_pilot_acceptance.py` execute the owner signup/verification → business/customer/catalog setup → invoice issuance → partial/final payments → reports → viewer invitation journey using CSRF-enforced clients and in-memory mail. They test role and cross-tenant denials; Linux CI also downloads and checks the issued PDF. These tests are isolated from the deployed database and do not certify live provider delivery or replace a browser accessibility review.

The availability workflow now runs when its checker/configuration changes on `main`, in addition to its schedule/manual trigger. Verify failure notifications separately; a successful job alone does not prove an alert reaches the incident owner.

## Pilot plan after gates pass

1. Select one initial business segment and an operator/support contact. Recruit 3–5 businesses with their consent; no customer outreach is automated here.
2. Use a separate pilot environment/database with the verified recovery coverage. Keep test data separate from real financial data.
3. For each owner, verify signup/email, create the business, review seller/tax settings, invite one colleague, and explain roles and support.
4. Complete customer → catalog → invoice draft → issue → PDF → partial/final payment → correction/reversal → dashboard/report reconciliation. Verify unauthorized tenant access is denied.
5. Record onboarding completion and time to first invoice, delivery failures, defects, request IDs, and operator response. PRD targets are at least 80% onboarding completion and first invoice within five minutes after setup; measure rather than promise these.
6. Resolve critical/high workflow, isolation and financial defects before expanding. Review pilot results and release gates before Phase 8 billing work.

No pilot tenants, invitations, charges, or real financial records are created by this plan.

## In-app milestone verification — 2026-12-02

The workspace implementation adds a tenant-owned setup timestamp and onboarding
review. Writes recheck active Owner/Admin permission, serialize with invoice
issuance using the tenant lock, and commit audit events atomically. Repeated
submissions preserve the original timestamp and audit event. Timestamp and user
fields must be present together, enforced by database constraints. Existing
businesses receive no invented setup time; their review can be recorded without
claiming an after-setup timing result.

Validation: 261 backend tests passed (one SDK check skipped), 92 subtests passed;
13 desktop/mobile browser checks passed (three viewport-specific skips). After
final styling, both owner-screen accessibility checks passed again. Real financial
and encrypted restore checks also passed with a nonempty onboarding record.
Django checks, migration consistency, Ruff and whitespace checks passed. Desktop
and 390px mobile milestone panels were visually inspected using synthetic data.

Migration `tenants.0005_pilot_onboarding` was applied only to the disposable review
and test databases. This implementation remains local and has not changed the
live service or admitted any pilot business.

## Workflow release — 2026-12-03

Commit `21aea73` passed [all CI jobs](https://github.com/amalshaaji/kanakkupro/actions/runs/47061343147)
and is live in Render deploy `dep-dc8i83e7bikc738ki640`. The release completed
migration application and pending-migration verification before serving traffic.
Both public health endpoints and sign-in returned 200; the Pilot guide correctly
redirected unauthenticated access to sign-in. The new account-link CSS is served.
No errors were returned in the queried release-log window. The pre-release
[scheduled encrypted backup](https://github.com/amalshaaji/kanakkupro/actions/runs/47002888685)
completed upload verification on December 3 at 05:54:21 Asia/Kolkata.

An authenticated live check of the milestone controls remains pending because
native browser access failed. No real business milestones or financial records
were created. This release deploys preparation tooling; the Phase 6 external gates
and operator pilot admission remain open. See [release evidence](evidence/phase7-workflow-release-2026-12-03.json).
