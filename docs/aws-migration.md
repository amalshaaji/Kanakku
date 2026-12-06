# AWS hosting migration for kanakku.online

Status: preparation only; no AWS resource, DNS change or cutover has been made.
Target account: `374222724251`; selected console region: Sydney (`ap-southeast-2`).
The owner has stated a US$100 credit balance. Credit eligibility, expiry and
remaining balance must be checked in AWS Billing before provisioning.

Read-only AWS verification on 2026-12-06 confirmed the intended account, a Free
plan, US$100 remaining credit and expiry on 2027-06-06. However, its plan status
is `NOT_STARTED`: Lightsail returned `SubscriptionRequiredException`, and EC2
and Route 53 returned `OptInRequired`. The owner subsequently confirmed that
the Blank Canvas project shows **Active** in AWS Settings. This does not resolve
the hosting API errors: service enrollment must be investigated before
provisioning can proceed. `NOT_STARTED` alone does not prove that project setup
is incomplete. No plan upgrade or advanced-feature activation was requested.

AWS's [supported-services list](https://docs.aws.amazon.com/accounts/latest/reference/supported-services-sign-up-new.html)
includes Lightsail, EC2 and Route 53 in the new experience's Free Tier. Sydney
is also one of its supported assigned project Regions. Do not upgrade the plan
or change advanced features merely to work around an unexplained subscription
error. If a service console provides no remaining setup step, the account owner
can request AWS Account support with this diagnostic text:

> Project Blank Canvas / account 374222724251 shows Active. CLI sign-in and STS
> work. In ap-southeast-2, Lightsail GetInstances/GetBundles return
> SubscriptionRequiredException (access key needs a subscription), and EC2
> DescribeVpcs returns OptInRequired (not subscribed). Route 53 also returns
> OptInRequired. Please check account service enrollment. No resources were
> created by this migration attempt.

## Proposed initial host

A Linux Lightsail instance with public IPv4 and 2 GB RAM is currently listed at
US$12/month, before tax, snapshots and other extras. This is a single-server
deployment; it does not provide automatic failover. Confirm the current bundle
and pricing in the target account. See [AWS bundles](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-bundles.html).

Keep the existing Neon PostgreSQL database for this application-host migration.
Check its region before choosing the final instance region: Sydney adds latency
if the database is elsewhere. A database migration is a separate operation.
Keep Render available throughout verification and DNS propagation.

## Account access

The console URL identifies an account and region; it does not provide CLI access.
Use AWS CLI v2.32 or newer with a temporary console sign-in:

```bash
aws login --profile kanakkupro --region ap-southeast-2
aws sts get-caller-identity --profile kanakkupro
```

The resulting account must match the intended account. IAM Identity Center users
can use `aws configure sso` instead. Do not put AWS keys in the app's `.env`, image,
source, chat or Compose file. See [AWS login documentation](https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-sign-in.html).

The operator completed temporary CLI sign-in during preparation. Production
database credentials, MFA encryption keys and email settings are not present in
the local workspace; transfer the existing deployment's settings privately to
the AWS host before starting the application.

## Verification status

The existing release/production-configuration suite passed 17 tests and 22
subtests. Ruff and diff whitespace checks passed. The Compose and CI YAML parsed,
and build-context exclusions were checked for environment files, AWS credentials,
Git metadata, private keys and backups. Docker is unavailable on the preparation
machine, so an image build and container runtime check have not run locally.
The new `container-build` CI job builds the image (including PDF verification)
and checks non-root, read-only startup, liveness and collected assets. Its smoke
server uses build-only settings without deployment secrets; it does not establish
production readiness or database connectivity. Record its actual result before
deploying an image. The corrected container job on commit `bcb0f70` passed in
[CI](https://github.com/amalshaaji/kanakkupro/actions/runs/47655002948), including
image/PDF build and non-root, read-only liveness/static-asset checks. The first
smoke test used a host rejected by its build-only settings; it was corrected to
use the allowed `localhost` host without widening production host permissions.

## Container and runtime configuration

The multi-stage `Dockerfile` builds CSS/vendor assets, installs locked Python
dependencies, collects static assets and verifies invoice PDF rendering. It runs
as a non-root user and reuses the existing startup release checks and PostgreSQL
advisory lock. No new application dependency is introduced.

```bash
docker build --platform linux/amd64 -t kanakkupro:RELEASE_COMMIT .
```

Build and test the image before placing it on the server. Store/pull an immutable
image tag or digest from a private registry, or transfer the tested image. Never
bake deployment secrets into the build. `.dockerignore` allows only build inputs.

Install Docker Engine and the Compose plugin on the selected Linux host. Keep
the SSH rule restricted to the operator's IP and expose only HTTP/HTTPS publicly;
port 10000 is internal to the Compose network. Assign a Lightsail static IPv4.

Place production settings privately in `/etc/kanakkupro/app.env`, mode 0600,
using `.env.production.example` as the key reference. Preserve the existing
`SECRET_KEY`, `MFA_ENCRYPTION_KEYS`, database credentials, direct migration URL,
email credentials and billing state. Changing MFA encryption keys would make
existing enrolled secrets unreadable. Do not copy the local development `.env`.
Keep runtime alert test IDs unset during migration to avoid sending test email.

Compose explicitly configures production settings, domain hosts and CSRF origins.
Only its Caddy proxy can reach the application port; Django trusts the HTTPS
forwarding header supplied by that proxy. Caddy persists its TLS state in volumes.

Copy `deploy/aws/compose.yaml` and `deploy/aws/Caddyfile` to the same server
directory, then set the image reference in the operator's environment:

```bash
export KANAKKUPRO_IMAGE=YOUR_PRIVATE_IMAGE_REFERENCE
docker compose -f compose.yaml config --quiet
docker compose -f compose.yaml up -d
docker compose -f compose.yaml ps
```

Avoid printing the expanded Compose configuration: it contains runtime secrets.
Startup performs the existing deployment checks, additive migrations, cache-table
setup and pending-migration verification before Gunicorn serves traffic.

## DNS and cutover

Public DNS observed on 2026-12-06 uses Name.com nameservers; the apex A record
was `91.195.240.94`. AWS hosting does not require changing nameservers to Route 53.
Manage records at the authoritative provider, preserving MX, TXT and other
existing records. After the AWS instance is ready, point the apex A record at
its static IPv4 and set `www` to a CNAME for `kanakku.online`. Check for conflicting
A/AAAA records and certificate-authority restrictions before certificate issuance.

Caddy obtains HTTPS certificates once DNS and ports 80/443 reach it. Verify both
domains, HTTP-to-HTTPS redirects, liveness/readiness, sign-in, CSRF-protected forms,
tenant switching and invoice PDF generation. Test the backend privately through
the server before DNS cutover; then verify public HTTPS through the domain.

Update availability probes and authorised billing callbacks to the new domain
only after HTTPS works. Retain one billing maintenance schedule and preserve
the webhook path until in-flight provider deliveries have been accounted for.
Do not enable payments or change entitlement enforcement as a side effect of
hosting migration. Complete existing paid-launch requirements separately.

Record the deployed image digest, health results, DNS values and rollback path.
Keep Render and its hostname available until propagation and authenticated checks
pass. DNS rollback points at the known working host; it does not undo migrations
or financial writes. Continue encrypted backups and monitoring throughout.
