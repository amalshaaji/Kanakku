# Billing Test-mode acceptance

Scope update: the owner stopped this provider setup on 2026-12-06 and requested
[Live integration](razorpay-live.md). The unrun cases below remain unverified;
they are not implicitly passed or converted to Live evidence.

Status on 2026-12-06: **pending rotated credentials and webhook configuration**.
The user asked to finish independent readiness work first. No real provider case
below has passed merely because local mocked tests passed.

## Prepare the environment

1. Rotate the previously shared Test API secret. Store the replacement API key and
   webhook secret privately in the intended deployment and billing worker secret
   stores. Confirm `RAZORPAY_MODE=test` and a matching `rzp_test_` key prefix.
2. Use dedicated synthetic businesses in the approved staging environment. Use a
   separate business for cancellation, final-cycle completion, failed renewals and
   one-time checkout; a business retains its subscription record after cancellation.
3. Apply migrations through the normal release, including `0010_billing_lifecycle`.
   Verify CI and the exact deployed commit, then public health and sign-in checks.
4. Configure the Test webhook at
   `https://kanakkupro.onrender.com/billing/webhooks/razorpay/` for the subscription
   lifecycle events under test. Configure the same webhook secret in the web app.
   Leave Live keys, public onboarding and global subscription enforcement off.
5. Use a verified platform operator with MFA to provision and publish the approved
   Test plans through the existing admin actions. Basic is ₹299/month and Pro is
   ₹499/month; both have 12 cycles. Inspect any existing attempt before creating
   another. The [subscription guide](phase-8-subscriptions.md) explains recovery.
6. Configure the `billing` GitHub environment and repository variables from the
   [scheduler setup](phase-8-subscriptions.md#scheduler-setup). Enable scheduled
   maintenance only after the matching Test credentials are ready. Run the
   maintenance workflow manually, verify both processing and health steps, then
   observe a real scheduled run. Configure failure notifications separately.

Razorpay documents Test-mode renewal/failure simulation through the Dashboard's
**Charge this now** control. Select a simulated success or failure there; use the
current provider test methods rather than real payment details. See the
[official subscription test scenarios](https://razorpay.com/docs/payments/subscriptions/test/).

## Execute and record

Record the commit, deployment, Test business UUID, non-secret provider reference,
timestamps, relevant event IDs, local verified state and workflow URLs for each
case. Keep payment details, raw payloads, signatures and credentials out of the
repository. Redact customer data from any screenshots.

| Case | Required observed result | Current evidence |
| --- | --- | --- |
| Hosted checkout | Owner chooses Basic/Pro and authorises the matching Test subscription. The provider reference is bound to that business; browser return alone grants no access. | Not run |
| First charge | A real signed Test webhook returns 202 after durable acceptance. A worker fetch confirms active state, paid count and current period. The Subscription page reflects verified access. | Not run |
| Renewal success | Simulated subsequent success updates the verified cycle/period after processing; no duplicate local subscription is created. | Not run |
| Failed renewal | Simulated failure becomes pending, and exhausted retries become halted when reported by the provider. Neither state has current subscription access; stored financial records remain readable. | Not run |
| Duplicate/out-of-order event | Provider resend or controlled replay in staging preserves one event per mode/event ID. Processing fetches current provider state instead of applying an older payload. | Not run |
| Missing webhook | Suppress delivery only for a dedicated Test endpoint/business. Scheduled reconciliation still refreshes provider state. Restore delivery after the case. | Not run |
| Period-end cancellation | Owner reviews and confirms. Dashboard verifies renewals stop at the same date. Paid access remains current until that date, subject to verification, then expires. No immediate cancellation/refund is substituted. | Not run |
| Final cycle | Complete the remaining simulated cycles on a separate Test business. No extra cancellation is attempted in the final cycle; access ends with the last paid period. | Not run |
| One-time captured payment | Standard Checkout capture is verified and recorded once; it grants no recurring subscription access. | Not run |
| Missing browser callback | On a separate one-time attempt, complete provider capture without submitting browser verification. Maintenance recovers the matching receipt, amount, currency and payment once. | Not run |
| Scheduling and alerts | Observe scheduled processing, then use a controlled Test-only failure/stale probe to verify the incident owner's notification receipt. Restore configuration and observe recovery. | Not run |

For webhook signature/retry handling, follow
[Razorpay's validation guidance](https://razorpay.com/docs/webhooks/validate-test/).
Retain a prior webhook secret only when needed for its outstanding retries; the
API secret and webhook secret are separate credentials.

## Inspect and recover

On the trusted operator host with the intended environment loaded privately:

```bash
python manage.py process_billing_events --limit 25
python manage.py reconcile_billing --subscription LOCAL_SUBSCRIPTION_UUID
python manage.py check_billing_health --max-age-minutes 60
GITHUB_REPOSITORY=amalshaaji/kanakkupro python -m scripts.check_billing_freshness
```

Use [cancellation recovery](phase-8-subscriptions.md#owner-cancellation) or
[one-time order recovery](razorpay-standard-checkout.md) for uncertain requests.
Do not recreate a provider object after a timeout. Cancellation confirmation
requires the merchant-dashboard check and the authorised operator's attestation.

The freshness monitor accepts only a successful processing step followed by a
successful health step in the same completed main-branch workflow attempt. Its
`event` field distinguishes `workflow_dispatch` from `schedule`. It returns
nonzero for stale/missing evidence or unavailable verification. A manual run is
not evidence that the schedule or notification delivery works.

Approve paid launch only after the real Test results, alert receipt, commercial
terms and prior release gates have been reviewed. This checklist does not enable
Live payments, enforce subscriptions globally or admit a pilot cohort.
