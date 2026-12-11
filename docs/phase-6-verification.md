# Phase 6 verification

Authentication update, 2026-12-08: authenticator-app support was removed locally
at the owner's request. Historical MFA checks below describe earlier releases;
see [current security behavior](production-security.md) for the replacement
verified-email and password access controls. Hosted rollout is separate.

Status: engineering checks passed and the hardening release is deployed. Operational
gates below remain open; this document does not authorize pilot admission.

## Current verification - December 11, 2026

Phase 6 remains open. The current checkout (`069787f`) passed 543 PostgreSQL
tests and 196 subtests, including real nonempty logical and encrypted financial
restore drills. One optional boto3 check was skipped; the backup workflow installs
that SDK. Desktop/mobile browser acceptance passed 39 cases with three
viewport-specific skips and no failures. Ruff, Django checks, migration-drift
checks, the frontend build and synthetic production deployment checks passed.
Python (38 locked packages) and npm audits reported no known vulnerabilities.

Verification used isolated loopback PostgreSQL and synthetic businesses; the
application `.env` and Neon were not changed. Missing local PDF libraries were
installed only under `.venv`, then the entire backend suite was rerun. The
four-client authenticated HTTP/PDF workload preserved financial totals and
returned 404 for foreign-tenant access. Its 84 ordinary requests had p95 111.46 ms;
the PDF request took 67.27 ms. These are local results, not AWS latency or
cold-start measurements.

Fresh anonymous AWS GETs returned 200 for home, login, liveness and readiness,
302 for admin and Pilot guide, and 301 from `www` to the apex. Login had private
no-store caching; the apex responses included HSTS, DENY framing, nosniff and
same-origin referrer policy. These checks do not establish authenticated behavior
or the exact deployed commit. The standalone readiness checker now defaults to
AWS, matching its workflow, and passed against the live endpoint. Hosted
workflow execution of this source correction has not yet been verified.

The repository now resolves to `amalshaaji/Kanakku`. Its latest CI run passed at
`3c8ef4b`; changes after the local checkout are confined to the unrelated portfolio
directory. The latest verified scheduled backup upload began December 10 at
16:49:11 UTC and was 17.114 hours old when checked. A scheduled availability run
also passed. Neither proves notification receipt, uninterrupted scheduling or
end-to-end recovery. See the [sanitized verification evidence](evidence/phase6-reverification-2026-12-11.json).

The AWS operator session has expired, so the deployed release, logs, SMTP
configuration and authenticated production journey could not be rechecked.
Remaining gates are real inbox/invitation acceptance, independent alert receipt,
provider-to-service recovery with protected secrets and measured RPO/RTO,
authenticated AWS performance, manual accessibility, and pilot operating/privacy
decisions. Current admin verification must follow the December 8 email/password
and verified-email policy above; historical MFA instructions are not current
acceptance criteria. No email, invitation, pilot admission or charge was made.

## Historical verified release - November 27, 2026

[CI run 38](https://github.com/amalshaaji/kanakkupro/actions/runs/46025851685)
passed all three jobs for commit `22ac7484c0a0328f24d729f72d8f27460daf89b1`:

- 201 backend tests passed. The two opt-in restore tests were skipped in that
  invocation, then both passed in the dedicated real PostgreSQL/age restore step.
- Production configuration, migrations, dependency audits and native build passed.
- Eleven desktop/mobile browser tests passed; the desktop invocation of the
  mobile-only navigation test was intentionally skipped. All audited owner screens
  passed the configured automated accessibility rules at both viewport sizes.
- The isolated single-worker HTTP workload and PDF request passed with unchanged
  financial totals and a foreign-tenant 404. The synthetic review artifact is
  retained for seven days on that run.

Render deployment `dep-dc4q7gm1egvs739ebb6g` became live at 15:39:21 UTC on
2026-11-27. Its `/health/ready/` check passed. A later public readiness check
returned HTTP 200 in 21.54 seconds after an earlier request timed out at 30 seconds.
This is not evidence of an acceptable cold-start or production latency SLO.

## Runtime error alerts

The application can use its existing email transport to send minimal runtime
alerts to explicitly configured operator inboxes. This adds no runtime dependency
or new external service account. Configure `RUNTIME_ALERT_EMAILS` with the approved
inboxes and set `RUNTIME_ALERTS_ENABLED=true` only after reviewing the destination.
Deployment checks reject enabled alerts without valid inboxes.

Alerts contain only a fixed event name, timestamp, deployment environment, generated
request ID, 5xx status and exception class. They exclude exception messages,
tracebacks, source paths, URLs, query strings, headers, cookies, request bodies,
user/customer details and tenant IDs. The original structured logs remain the
source for request-ID correlation.

The shared cache permits one alert per five minutes across all workers. Cache or
transport failures cannot replace the original response; cache failure suppresses
sending to prevent unthrottled mail. The SMTP connection timeout is three seconds.
Delivery failures use a separate console-only logger and cannot recursively send
alerts. Review/test settings disable alerts and outbound mail.

With a trusted deployment environment loaded, the following command sends a
synthetic event to the configured operator inboxes without breaking an application
route:

```bash
python manage.py check --deploy
python manage.py send_runtime_alert_test --send
```

The JSON result `provider_accepted` is not proof of inbox delivery. Verify the
request ID in the actual inbox before closing this gate. This is bounded email
notification, without error aggregation or durable retry. It shares the email
provider's availability. A dead process cannot send email; retain the independent
availability workflow and verify its failure notifications.

For a platform without interactive shell access, set `RUNTIME_ALERT_PROBE_ID` to a
new UUID for one explicitly requested release probe. After the normal release
checks, startup invokes the same command with `--probe-id UUID`. A persistent
audit claim prevents that ID from attempting mail again across cache expiry and
process restarts. Probe failure cannot block startup. Remove the variable after
checking the safe status log and matching inbox message. A retry requires a new
UUID; provider acceptance alone still does not establish inbox delivery.

Fifteen local tests passed for metadata privacy, real 500/503 request correlation,
concurrent rate limiting, cache/transport failure, the audited operator probe and
its nonblocking release boundary, and deployment checks.

The deployed Render service uses `/health/ready/` as its HTTP health check. Runtime
alerts are enabled for the operator-approved destination. At 15:39:09 UTC on
2026-11-27 the actual Gmail message matched probe request ID
`c399c557c0c44af1842730e70150d3e9`; Render logged `provider_accepted` for that same
ID. Gmail classified it as Spam despite passing SPF, DKIM and DMARC. Transport and
recipient delivery are proved; reliable operator inbox placement remains open.
The one-time probe marker was cleared using Render's Save only option for the next
deployment. Its existing audit claim prevents the running release from repeating it.

## Isolated review environment

`config.settings.review` and `scripts.pilot_review` require a localhost PostgreSQL
database whose name begins `test_pilot_review_`. They reject hosted databases and
host/service overrides. Seeding refuses existing users/businesses; it never clears
an existing database. Use a freshly created disposable database and an ephemeral
`PILOT_REVIEW_PASSWORD` of at least 16 characters. No staff/superuser is created.
Email and runtime alerts are disabled in this environment.
Only this guarded review configuration allows 100 legitimate logins per minute
from the shared localhost IP for accelerated browser runs. Failed-login limits
remain active.

```bash
# Load the new local review database URL and an ephemeral password privately.
export DJANGO_SETTINGS_MODULE=config.settings.review
python -m scripts.pilot_review --invoices 100
python manage.py runserver 127.0.0.1:8765 --noreload
```

The synthetic fixture contains two isolated businesses, owners and a viewer, 100
customers, 20 catalog items, 200 invoices and 10 credit notes, 1,010 document lines,
partial payments and reversals. It uses the application issuance/payment services.
Never load this dataset into the deployed database.

## HTTP workload evidence

In a second terminal using the same private review environment:

```bash
python -m scripts.benchmark_pilot --base-url http://127.0.0.1:8765 --output /private/tmp/pilot-benchmark.json
```

Use `--include-pdf` when native PDF libraries are installed. Four concurrent
authenticated clients exercise dashboard, customer/catalog/invoice lists, financial
reports, pilot guide and invoice detail over HTTP. Checks require the correct
business's rendered content, a 404 for a foreign invoice, and unchanged financial
totals. Redirects are rejected rather than mistaken for successful page responses.

The [2026-11-27 local report](evidence/phase6-local-benchmark-2026-11-27.json)
recorded 84 successful requests: median 32.59 ms, p95 45.67 ms, maximum 49.47 ms.
The foreign invoice returned 404. This used the threaded Django development server
on local PostgreSQL 18.7, without PDF rendering. It does not establish Render/Neon
latency, browser LCP, production capacity or a cold-start SLO.

The CI `pilot-review` job repeats the fixture and workload using one Gunicorn
worker, includes a real PDF request, and preserves aggregate benchmark and browser
reports as a seven-day artifact. No production credentials are supplied to this job.

## Browser and accessibility checks

Development-only Playwright and axe dependencies allow CI to repeat the desktop
and mobile journeys and WCAG 2.2 A/AA automated checks. The browser configuration
refuses external origins; each test also blocks nonlocal requests. Test artifacts
contain only synthetic review data.

```bash
npm run test:browser
```

The checks cover the keyboard skip link, mobile keyboard navigation, core forms
and list/report screens, contrast/labels, horizontal overflow, invoice issuance,
partial/final payments, a PDF download, foreign-tenant denial and viewer denial.
Manual local browser verification on 2026-11-27 completed an INR 118.00 invoice,
payments of 50.00 and 68.00, zero outstanding and matching dashboard changes.
The 390 px mobile view had no page-level horizontal overflow and its menu opened
from the keyboard. The review found the skip-link target could not take focus;
both application and account main landmarks now have `tabindex=-1`, with a browser
regression check. Automated findings also identified low-contrast form labels and
help links; these now use the darker shared text color.

Automated scans do not certify WCAG conformance. Screen-reader semantics, zoom,
focus order, actual device behavior and content meaning still require review.

### Narrow-screen and keyboard review, 2026-11-29

A fresh isolated localhost fixture was reviewed without issuing documents or
recording payments. The catalog filter overflowed at 640 CSS pixels; it now uses
two columns until the desktop breakpoint. The reports activity grid now permits
its table container to shrink. Removing the global 320 px body minimum also lets
the page fit when a vertical scrollbar reduces available width below 320 px.
Six table scroll containers now have explicit keyboard focus and accessible names,
consistent with the existing financial-report and team tables. Browsers may focus
scroll containers implicitly; the change makes that behavior explicit and named.

After rebuilding assets and restarting the review server, all twelve core screens
passed page and form-control bounds at 320, 640 and 1024 px, using the document's
client width rather than the viewport width. Invoice items and Payments regions
both accepted keyboard focus, displayed an outline and scrolled with ArrowRight.
Keyboard login, skip-link targeting, mobile navigation and team-table scrolling
were also checked. Read-only counts and row digests for nine business/financial
models matched the pre-review snapshot. Login state changes are excluded from that
comparison. Added CI regressions cover the width matrix and invoice-table scrolling.

[CI run 46248000088](https://github.com/amalshaaji/kanakkupro/actions/runs/46248000088)
passed backend checks, native build and the desktop/mobile review for commit
`4dd2e20427cefcb026fbb7bac287f62fc741dc6d`. Render deployment
`dep-dc5v5fkipgvc73b8pe60` became live at 09:40:46 UTC on 2026-11-29.
The public readiness endpoint returned HTTP 200 in 0.606 seconds immediately
afterward; this warm request does not establish a cold-start or latency SLO.
Read-only live checks of catalog, customer, invoice and activity-report pages at
320, 640 and 1024 px passed all twelve page bounds and named-region checks.
Live invoice detail was not exercised because there are no issued invoices in
the operator workspace; its scrolling was verified with synthetic data locally
and in CI. No live business records were created or changed for this review.

These checks do not establish screen-reader conformance, actual 200% text zoom,
400% browser zoom, or behavior on physical mobile devices. Those manual launch
checks remain open alongside the deferred owned-domain email work and platform MFA.

## Recovery evidence

On 2026-11-27 both real PostgreSQL dump/restore tests passed locally, including
age encryption/decryption and equality of the critical financial/audit manifest.
The existing private recovery identity also decrypted a synthetic local canary
encrypted to the documented public recipient. No private identity was copied or
uploaded, and no deployed records were read or changed for these checks.

The operator explicitly approved the Neon → GitHub Actions → private B2 transfer
and confirmed a recovery-key copy outside this project on 2026-11-27. The enable
flag is saved. The [live encrypted upload](https://github.com/amalshaaji/kanakkupro/actions/runs/46057506524)
passed on 2026-11-28, including version/size, 30-day COMPLIANCE retention and SHA-256
readback. See [object evidence](evidence/phase6-b2-backup-2026-11-28.json).
Both application recovery with an extension exception and a later strict local
restore of the complete logical archive are verified below. Scheduled delivery
and end-to-end provider/service recovery remain open in
[the backup runbook](encrypted-backups.md).

On 2026-11-28 the isolated encrypted-file restore verifier passed sixteen safeguard
tests and both real PostgreSQL recovery tests. It verifies the downloaded digest,
restores only into an empty local drill database, checks migrations and generates
the financial/audit manifest with mail disabled. The full financial fixture
manifest matched after actual age decryption and restoration.
[CI for the restore verifier](https://github.com/amalshaaji/kanakkupro/actions/runs/46059228932)
passed backend checks, native build and desktop/mobile review for commit `7fc25da`.

The authenticated B2 download matched the run-10 ciphertext SHA-256 and size.
The first strict restore failed atomically because local PostgreSQL lacks Neon's
`pg_session_jwt` extension; the target remained empty. Code and recovered schema
inspection found no Neon JWT function use, RLS policies or enabled row security.
The explicit `--omit-neon-session-jwt` option then omitted only its extension and
comment entries, preserving all application objects and data. It reports
`application_restored_and_verified` and `full_archive_restored: false`; this is
not evidence of full provider/authentication recovery.

On 2026-11-28 at 13:42:49 Asia/Kolkata, this application restore passed migration
checks (44 applied migrations) and generated the 18-model manifest. It took
0.927 seconds after local input validation; download, operator access and service
recovery are excluded. A read-only transaction confirmed all ten expected
financial/audit guard triggers enabled, no unvalidated public constraints, no
orphaned checked tenant relations and a zero-balance summary for the one tenant.
Mail was disabled. There are four audit records, but no invoices, payments or
reversals. No independent same-snapshot source manifest exists, so source equality,
nonempty live financial reconciliation, multi-tenant recovery behavior and
end-to-end RPO/RTO are not established. Twenty safeguard tests and both real
synthetic financial restore tests passed after the compatibility change.
[CI for the live-backup recovery change](https://github.com/amalshaaji/kanakkupro/actions/runs/46124918571)
passed backend checks, native build and desktop/mobile review for commit `e8ffd33`.
The private restored database is retained for authorized inspection/cleanup; the
local server is stopped and the read-only tool image is unmounted.

### Strict archive restore including the Neon extension

On 2026-11-28 at 14:15:38 Asia/Kolkata, the exact run-10 ciphertext passed the
default strict verifier into another new, empty localhost database. There was no
extension omission or archive selection. The result is `restored_and_verified`,
`full_archive_restored: true`, `omitted_extensions: []`, with plaintext scratch
removed. The verifier/decrypt/restore/migration/manifest stage took 0.922 seconds;
this excludes download, toolchain/extension preparation and service recovery.

The genuine `pg_session_jwt` 0.5.0 extension was built from
[Neon source commit `937a79a`](https://github.com/neondatabase/pg_session_jwt/tree/937a79a65e596d916295d078b3a82ab421291665)
using pgrx 0.16.1 and Rust 1.91.1 for a private PostgreSQL 18.7 copy. Source,
versions, build adjustment and artifact digests are recorded in the object
evidence. Temporary toolchain paths were explicit; the user's home-directory
state was restored after an initial installer path correction.

All 18 critical-model digests and all 44 applied migrations matched the earlier
application restore of the same ciphertext. Read-only checks passed the ten
financial/audit guards, public constraint validation, checked tenant relationships
and zero-balance summary. The restored extension accepted a synthetic signature
and rejected wrong-key and expired tokens; test keys lived only in memory. A
second manifest confirmed these checks did not change application records. Mail
was disabled. The private database remains for inspection, its server is stopped,
and the source tool image is unmounted.

This closes strict local logical-archive restoration, including the previously
unavailable extension. It does not recover Neon's infrastructure, source
ownership/ACLs, application/MFA secrets or service routing. Provider JWT keys and
deployed login/MFA were not tested. The backup's financial tables remain empty,
and the same-ciphertext comparison is not an independent source checkpoint.
End-to-end RPO/RTO and populated live financial reconciliation remain open.

## Backup freshness monitoring

On 2026-11-28 a read-only check of actual GitHub metadata identified manual run
10 as the latest verified upload, with its upload step starting at
2026-11-27 19:33:43 UTC. Its age was below the 24-hour alert threshold. The
workflow remains active, but the latest scheduled record is still the earlier
skipped run; successful scheduled delivery is not established.

The existing availability workflow now checks backup freshness in a separate job
when backups are enabled. It uses only a read-only Actions token and requires a
successful upload step in the current attempt of a successful main-branch backup
run. Twenty-three offline tests passed, including missed/stale backups,
storage-only checks, failed/skipped steps, reruns, timestamp validation and private
failure output. An older-than-24-hour upload, no qualifying upload within the
bounded history, or unavailable verification fails the monitoring job. This does
not prove B2's current accessibility or restoration, and the shared GitHub
scheduler can delay/drop either workflow. Independent monitoring and actual
failure-notification delivery remain operator gates.

The [first live monitor run](https://github.com/amalshaaji/kanakkupro/actions/runs/46125877791)
passed both readiness and backup freshness on 2026-11-28. The
[CI run for commit `f339c5c`](https://github.com/amalshaaji/kanakkupro/actions/runs/46125877774)
passed backend checks, native build and desktop/mobile review. This is a
push-triggered monitor result; no successful scheduled backup or fresh
missing-backup alert email was observed by this check.

## Email delivery metadata review — 2026-11-29

Gmail searches and metadata-only reads confirmed application verification,
runtime-alert and sign-in-code messages on 2026-11-26, 2026-11-27 and 2026-11-29,
respectively. All three were in Spam, with SPF, DKIM and DMARC passing. Message
bodies, sign-in codes and private links were not opened. Authentication-header
success does not establish inbox placement or explain Gmail's classification.
Targeted searches found no password-reset or invitation delivery evidence.
See [safe email evidence](evidence/phase6-email-delivery-2026-11-29.json).

After separate approval of the registered account recipient, one reset test was
submitted. Its email arrived on 2026-11-29 at 13:59:06 Asia/Kolkata in Spam, with
SPF/DKIM/DMARC passing. No password change was submitted by the agent. The
operator then reported a Bad Token page. Only that reset message was inspected
privately afterward: its direct HTTPS link was correctly structured and four
minutes old at inspection, within the configured one-hour timeout. The agent did
not follow the link or expose its token.

Live route logs show the link was initially accepted: GET returned 302 and then
the reset form returned 200. Later POSTs returned 302 and 200 on the reset route.
No password or token was read from those logs. Thirteen synthetic PostgreSQL
auth/delivery tests passed, covering the signed-in fresh link, repeated GETs,
the rendered form action, a fresh browser using the original email link, loss
of the redirected form's session, login invalidation and SMTP failure handling.
They do not reproduce rejection of an unused fresh original link. The operator's
browser sequence and exact rejection cause remained unconfirmed at that stage.
Email delivery is verified; live reset completion and dependable inbox placement
are not. No invitation was created during this check.

The operator subsequently confirmed using the new 13:59 email and seeing Bad
Token after submitting a new password. A further synthetic signed-in submission
test completed successfully, then rejected reuse of the old link as expected;
eleven focused submission/delivery tests passed. [CI for `e72571c`](https://github.com/amalshaaji/kanakkupro/actions/runs/46243917982)
passed backend checks, native build and desktop/mobile review. Whether the live
password change completed must still be confirmed by a private sign-in check;
the error alone does not establish that it failed. No token-validation policy,
password, production configuration or live application code was changed.

The operator then explicitly confirmed successful sign-in with the newly
submitted password on 2026-11-29. This verifies live reset completion by operator
confirmation. The exact reason for the subsequent Bad Token page remains
unconfirmed; it did not mean the password change failed. The agent did not enter
or learn either password. Invitation delivery and reliable inbox placement stay
open, and live MFA remains pending.

One separately approved Viewer invitation was then sent to the operator-controlled
test address. The team page confirmed one member and one pending Viewer invite,
expiring on 2026-12-06 at 09:10 UTC (displayed to minute precision). Its email
arrived on 2026-11-29 at 14:40:41 Asia/Kolkata in Spam, with SPF/DKIM/DMARC passing.
Only metadata was read; the invitation link was not opened or accepted. This
verifies invitation delivery, not live acceptance or dependable inbox placement.

The invitation's From header uses a Brevo replacement domain. This is consistent
with Brevo's handling of free/unauthenticated sender domains, but the provider
account settings and Gmail's classification cause have not been verified.
An operator-controlled sender domain is needed for the next authentication
review; no domain purchase, DNS change or sender change was performed.

### AWS SMTP and owned sender domain — 2026-12-06

After authorizing the AWS host IP `3.24.79.35/32` in Brevo, the production
`check_email_transport` probe authenticated successfully. The probe sent no email.
Brevo had no authenticated sending domains and flagged the existing freemail sender
as not recommended. The dedicated subdomain `mail.kanakku.online` is now authenticated
and branded with `em.mail.kanakku.online`; all seven Brevo TXT/CNAME records were
verified. The existing apex and `www` A records were left unchanged. Brevo now has
the verified `KanakkuPro <notifications@mail.kanakku.online>` sender, and AWS
`DEFAULT_FROM_EMAIL` uses it. The app container restarted and returned to healthy.
No message was sent. Inbox placement and invitation acceptance remain open. See
[AWS SMTP evidence](evidence/aws-smtp-transport-2026-12-06.json).

A read-only AWS account aggregate on 2026-12-06 found two active verified users,
zero active staff/superusers, and no superuser TOTP or recovery-code authenticators.
No account identifiers or secrets were returned. There is currently no platform
admin account on which to verify live MFA/recovery; owner selection and access
assignment are required before enrollment. See [aggregate evidence](evidence/aws-admin-mfa-status-2026-12-06.json).

The operator asked to move on from MFA setup, so live enrollment/recovery stays
pending. A fresh reset delivery test must use an explicitly approved recipient;
the signed-in application account differs from the earlier runtime-alert address.
No password change or privilege grant is part of this delivery check.

## Remaining operator gates

On 2026-11-29, [scheduled backup delivery](https://github.com/amalshaaji/kanakkupro/actions/runs/46134688009)
was verified: the scheduled run and actual encrypted-upload step both succeeded
on 2026-11-28 at 15:50:57 Asia/Kolkata. The later
[scheduled monitor](https://github.com/amalshaaji/kanakkupro/actions/runs/46218066111)
passed readiness and backup freshness on 2026-11-29. This closes the previously
unobserved scheduled-delivery check. The object version and restore evidence in
the existing evidence file still refer to manual run 10, not this later object.

- Complete end-to-end provider/service recovery. The earlier B2 object's strict
  local logical restore includes `pg_session_jwt`; scheduled upload and freshness
  monitoring have now also passed.
- Resolve alert inbox placement; the approved runtime probe arrived in Gmail Spam.
- Resolve dependable inbox placement. Approved reset and Viewer invitation emails
  arrived in Spam; new-password sign-in was confirmed. The invitation stays pending.
- Verify deployed platform-admin MFA/recovery, credential replacement and least
  privilege for database/operator access.
- Measure representative authenticated deployed latency/cold starts and finish
  manual accessibility review. The 2026-12-06 anonymous GET baseline is recorded
  in [latency evidence](evidence/aws-anonymous-latency-2026-12-06.json); it does
  not close the signed-in or cold-start gate. A live 320 CSS-pixel keyboard review
  found the public `Create account` navigation button clipped. The source now uses
  `Sign up` below 640 px; commit `a017599` is deployed on AWS. The live page has
  no horizontal overflow at 320, 640 or 1024 CSS px. See [mobile review evidence](evidence/aws-mobile-header-review-2026-12-06.json).
  Screen-reader, zoom and
  physical-device review remain open.
- Approve support/incident ownership, nonfinancial retention/deletion, privacy/terms
  and the consenting 3–5-business pilot cohort.

Keep Phase 6 open until this evidence is recorded. Phase 7 begins with the agreed
pilot cohort; Phase 8 billing follows a reviewed pilot outcome.

## Release recheck — 2026-12-02

Phase 6 remains open; Phase 7 admission has not been approved by verification.
The current workspace passed `ruff check .` and `python manage.py check`.
The full pytest attempt reported 121 passed, one skipped and 135 setup errors
because the configured local PostgreSQL service was unavailable. This is not a
passing regression run. The workspace has no npm executable, so the frontend
build could not run. The public readiness checker also failed; its result alone
does not identify whether the service, network or provider caused the failure.

The pending MFA recovery tests remain in `apps/accounts/test_security.py`.
Their earlier recorded success does not substitute for a passing current run.
Restore a disposable PostgreSQL test environment and Node 22/npm, rerun CI checks,
and investigate readiness before attempting release. The remaining operator
gates above (sender inbox placement, deployed MFA, complete service recovery,
manual accessibility, performance and operational policies) still require actual
evidence; no pilot cohort was admitted by this recheck.

### Follow-up environment diagnosis — 2026-12-02

Recovered an existing standalone Node/npm runtime and restored npm dependencies.
The ChatGPT-bundled Node rejects third-party native modules under macOS library
validation; using the existing standalone runtime instead successfully compiled
Tailwind CSS and copied the HTMX vendor asset. A matching local macOS Lightning
CSS package was installed without changing the package manifest or lockfile.
This verifies the asset build steps, not a clean cross-platform CI run.

The first public readiness attempt failed at sandbox DNS resolution. A subsequent
network-approved HEAD request timed out after 30 seconds with no response bytes.
Neither result proves an application outage. PostgreSQL tools/service were not
found in the checked local locations, so database-backed regression verification
remains blocked pending an isolated PostgreSQL environment.

### Isolated regression recovery — 2026-12-02

The earlier environment blockers were resolved with temporary PostgreSQL 16.6,
UTF-8 databases, native PDF libraries and age. All data used here was synthetic;
no hosted database or real financial records were changed.

- Full backend run with real financial and encrypted restore checks enabled:
  **256 passed, 1 skipped, 92 subtests passed** in 20.90 seconds. The skipped
  SDK contract check requires boto3, which is installed by the backup workflow.
- Ruff, migration consistency and production deployment checks with synthetic
  configuration passed (the deployment check reported one silenced check).
- MFA tests now use real transaction commits: recovery sign-in, single use,
  wrong-account rejection, authenticator removal and recovery-code regeneration
  all passed. The previous TestCase callback capture executed after the response
  had saved its session; TransactionTestCase exercises the real request timing.
- A new network-approved GET to public readiness returned HTTP 200 in 0.767
  seconds. This is a single warm observation, not deployed cold-start evidence.
- The four-client synthetic workload passed with 210 issued documents and 1,010
  lines, unchanged financial totals, route p95 44.93 ms and PDF 507.28 ms.
  See [local benchmark](evidence/phase6-local-benchmark-2026-12-02.json).
- Browser review identified an undersized password-reset link. Account-form
  links now have a minimum 24px clickable height; compiled CSS was rebuilt.

This closes local database regression and PDF/financial-restore verification for
this workspace. Provider/service recovery, real deployed MFA, dependable inbox
placement, manual screen-reader/zoom checks, representative deployed performance
and operator policy/cohort decisions remain open. Nothing here approves pilot
admission or replaces those gates.

The final installed-Chrome headless desktop/mobile run passed **13 checks**, with
three viewport-specific checks skipped by design, in 20.1 seconds. It covered
keyboard navigation, automated accessibility, narrow reflow, tenant/role denial,
and invoice → payments → PDF journeys. This does not constitute a manual
screen-reader/device/native-zoom review. The default Playwright launch initially
failed because its matching headless-shell download was absent; the successful
run used a temporary config pointing to installed Google Chrome.

### Live operations recheck — 2026-12-02

With the operator-confirmed Render workspace, the live service is unsuspended on
Free in Oregon. Deploy `dep-dc5v5fkipgvc73b8pe60` remains live at `4dd2e20`.
The local MFA test and account-link accessibility changes have not been deployed.
Live auto-deploy is **on commit**, unlike the checked-in Blueprint's `off` value;
a future push must account for that deployment behavior.

The [latest scheduled availability run](https://github.com/amalshaaji/kanakkupro/actions/runs/46927978263)
passed both readiness and backup freshness on December 2. Its readiness step ran
from 16:42:33 to 16:43:33 UTC; step duration is not a server-latency measurement.
The [latest scheduled backup](https://github.com/amalshaaji/kanakkupro/actions/runs/46723341540)
completed the actual encrypted upload verification on December 1 at 19:12:47 UTC
(December 2 at 00:42:47 Asia/Kolkata). This confirms recent scheduled delivery,
not recovery of that exact object or end-to-end RPO/RTO.

Today's queried error-log window returned no errors. Selected failure/restart/
suspension events returned none. Sampled memory peaked near 170 MiB against a
512 MiB limit. HTTP latency/request-count metrics were unavailable; sampled
readiness application logs were HTTP 200 with 108–499 ms server duration.
A public sign-in GET nevertheless timed out after 30 seconds without response
bytes. This reinforces the need for deployed latency/cold-start investigation;
the cause is not established by these observations.

See [live operations evidence](evidence/phase6-live-operations-2026-12-02.json).
No service plan, credentials, provider configuration or real tenant data changed.

The subsequent public sign-in retry returned HTTP 200 in 2.655 seconds. Headers
confirmed private/no-store caching, HSTS (3,600 seconds, includeSubDomains),
DENY framing, nosniff and same-origin referrer policy. Recovery on retry does not
explain the earlier timeout or close the representative-performance gate.
