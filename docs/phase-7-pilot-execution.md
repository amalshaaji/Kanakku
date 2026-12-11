# Phase 7 pilot execution kit

Authentication update, 2026-12-08: authenticator-app support was removed locally
at the owner's request. Historical MFA checks below describe earlier releases;
see [current security behavior](production-security.md) for the replacement
verified-email and password access controls. Hosted rollout is separate.

Prepared on December 2, 2026. Status: preparation started; no businesses admitted.
The [Phase 6 gate register](phase-7-pilot.md#phase-6-gate-register) remains open.

## Current execution handoff - December 11, 2026

The owner confirmed the sequence: close Phase 6 verification, execute the pilot,
then complete Phase 8 payment activation. Optional expansion is separate.
The [current Phase 6 evidence](evidence/phase6-reverification-2026-12-11.json)
records successful isolated engineering/browser/restore checks, anonymous AWS
checks and backup freshness. It does not establish authenticated production
acceptance, email delivery, alert receipt, full service recovery or manual review.
The AWS session has expired and needs operator reauthentication. No pilot business
has been admitted. Segment, operator/support arrangements and pilot-environment
decisions below remain unfilled; do not invent participants or consent.

For step 1 below, use the December 8 password/verified-email admin policy instead
of the historical MFA criteria. The December 7 handoff remains historical.

## Execution handoff — December 7, 2026

Pilot guide, setup timing, feedback tracking, onboarding review and the read-only
`pilot_status` report are implemented. The AWS release evidence records commit
`8e6c40327e006e3818549b52cd30d2f39a554712`; it does not constitute pilot admission.
The latest public checks returned 200 for liveness, readiness and login, and
302 login redirects for the admin and pilot guide. Authenticated production
workflows have not yet been verified.

Execute the following in order. Record evidence before marking any item done.

| Step | Deliverable | Current blocker |
| --- | --- | --- |
| 1. Finish launch verification | Reviewed Phase 6 evidence for email/invitation delivery, MFA/recovery, service recovery, alerts, performance and accessibility | Host SSH identity unavailable; further live and manual checks outstanding |
| 2. Confirm pilot operation | Named operator and backup, target segment, support hours, incident contact, privacy/terms and exit procedure | Product-owner decisions outstanding |
| 3. Select pilot environment | Explicit environment/database decision with recovery coverage and synthetic data separation | Not yet selected; production hosting alone is not approval |
| 4. Admit the initial cohort | Consent references and operator admission for P01–P03 | Steps 1–3 must pass; no participants recorded |
| 5. Run supervised sessions | Per-business onboarding, invoice timing, delivery checks and reconciliation | Requires admitted participants |
| 6. Review outcomes | Completion rate, individual invoice times, defect resolutions and owner closeout decision | Requires actual pilot evidence |

An email recipient has been approved in the operator conversation for launch
delivery tests. Keep that address outside Git. Approval alone does not prove a
message was sent or delivered. No live test messages or pilot invitations were
sent during this preparation.

For each session, keep a restricted record with participant code, operator,
release commit, start/end time in Asia/Kolkata, consent reference, setup timestamp,
first issued-invoice timestamp, reconciliation reference, delivery result,
defect references and next review date. Never include passwords, recovery codes,
invitation tokens or customer financial payloads in repository evidence.

Use the existing read-only report after the business and reviewer exist:

```bash
python manage.py pilot_status --tenant TENANT_UUID --reviewer OWNER_OR_ADMIN_USER_UUID
```

Save its result with the session evidence in the restricted operator location.
`operator_admission_verified: false` is intentional: the command reports business
preparation and cannot approve a cohort or close the external release gates.

## Launch record

Complete this record before inviting pilot participants. Keep personal contact
details and consent evidence in a restricted operator location, outside Git.

| Decision | Current value |
| --- | --- |
| Initial business segment | Pending product-owner selection |
| Cohort size | 3–5 consenting businesses |
| Pilot environment and database | Pending; separate from synthetic review data |
| Release commit / live deploy | Pending pilot release |
| Phase 6 evidence review / reviewer / date | Pending |
| Pilot operator and backup operator | Pending assignment |
| Support channel and staffed hours | Pending approval |
| Incident escalation channel | Pending approval |
| Pilot start and review dates | Set after release gates pass |
| Participant privacy/terms and exit process | Pending approval |

## Cohort tracker

Use participant codes in this repository. A candidate slot does not represent a
recruited or consenting business. Add dates with timezone when evidence exists.

| Slot | Consent reference | Admission reviewer/date | Onboarding | Setup completed at | First invoice at | Reconciliation | Open critical/high defects |
| --- | --- | --- | --- | --- | --- | --- | --- |
| P01 | Pending | Not admitted | Not started | — | — | Pending | Not assessed |
| P02 | Pending | Not admitted | Not started | — | — | Pending | Not assessed |
| P03 | Pending | Not admitted | Not started | — | — | Pending | Not assessed |
| P04 (optional) | Pending | Not admitted | Not started | — | — | Pending | Not assessed |
| P05 (optional) | Pending | Not admitted | Not started | — | — | Pending | Not assessed |

## Onboarding session

Run one supervised session per admitted business. Record the participant code,
reviewer, release, timestamp and outcome for each step. Use the business's
**Settings → Pilot guide** to record its own checks and feedback.

1. Confirm consent, the support contact, supported India V1 scope and exit process.
2. Have the owner sign up, receive verification email and sign in. Record inbox
   placement and elapsed delivery time without copying passwords or email tokens.
3. Create the business and review seller settings, billing details, customer and
   catalog classifications with the owner. In **Settings → Pilot guide**, choose
   **Record setup complete** before issuing the first invoice. Its server timestamp
   starts the after-setup timing measure and cannot be restarted or backdated.
4. Have the owner create and issue an intended invoice, download its PDF, and
   confirm stored details, line totals, rounding and document numbering.
5. Record actual payments only when they occurred. Verify partial/final balances
   against the owner's records. Exercise correction/reversal edge cases with
   synthetic data in a separate review environment rather than inventing entries
   in the business's financial ledger.
6. With explicit recipient and role authorization, invite a colleague and verify
   acceptance. Check permitted views and denied writes for that role; perform
   cross-tenant adversarial checks only with synthetic review accounts.
7. Reconcile issued documents, receipts, reversals and outstanding balances with
   the owner. Record unresolved discrepancies and an evidence reference.
8. Confirm keyboard/device usability, collect feedback, assign follow-up owners
   and record whether onboarding completed or where it stopped. Once all business
   checks pass and high-priority issues are resolved, choose **Record onboarding
   review**. Operator admission and cohort closeout remain separate decisions.

## Measurement record

| Measure | Calculation / evidence | Review criterion |
| --- | --- | --- |
| Onboarding completion | Completed businesses / all admitted businesses; report counts and withdrawals separately | At least 80%; do not silently exclude unsuccessful sessions |
| Time to first invoice after setup | First issued invoice timestamp minus separately recorded setup-complete timestamp | Within five minutes after setup; report each participant and misses |
| Total onboarding time | Business creation to first issued invoice, as shown by the app | Context only; includes setup and is a different measure |
| Financial correctness | Owner-approved reconciliation reference per business | No unresolved financial discrepancy |
| Email reliability | Flow, provider, inbox/spam result, elapsed time and review timestamp | Investigate every failed or spam delivery |
| Defects and support | Severity, reproducible steps, safe request ID, assignee, resolution and retest | Resolve critical/high workflow, isolation and financial defects before expansion |

Do not label draft invoices as issued, simulations as real payments, or a
successful local test as a pilot participant's result. Avoid customer payloads,
private invitation links and credentials in feedback or evidence files.

## Daily review and pause conditions

During the agreed pilot window, the assigned operator checks readiness, verified
backup age, incident notifications, unresolved feedback and affected participants.
Record actual review times; a schedule alone is not evidence of coverage.

Pause new admissions for suspected tenant exposure, unexplained financial totals,
unavailable recovery coverage, failed account access or an unresolved critical
incident. Follow the [incident runbooks](operations.md#incident-response), record
containment and recovery evidence, and obtain an operator review before resuming.

## Pilot closeout and Phase 8 decision

Record the cohort size, completion fraction, each after-setup invoice time,
reconciliation outcomes, delivery problems, support effort, unresolved defects
and participant feedback. Link evidence and name the reviewer and review date.

The product owner decides to extend, revise or complete the pilot after reviewing
these results and the release gates. Phase 8 subscription billing starts only
after that decision is recorded. This kit does not create invitations, charge
participants, approve legal terms or certify readiness.
