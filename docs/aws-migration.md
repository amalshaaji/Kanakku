# AWS hosting migration for kanakku.online

Status: the AWS app is live and database-ready. Name.com apex and `www` A records
point to the AWS static IP, Caddy has issued HTTPS certificates, and public route
checks pass. Render's Web Service remains suspended by the owner.
Target account: `470693845147`; region: Sydney (`ap-southeast-2`).

The `kanakkupro` Lightsail instance runs Ubuntu 24.04 on bundle `small_3_2`
(2 GB RAM, currently listed at US$12/month before tax and extras) and has static
IPv4 `3.24.79.35`. CloudFormation stack `KanakkuProHost` has termination
protection. The old `kanakkupro-prod` instance was deleted during the reset.
The separate `OpenClaw-1` instance was preserved because it is unrelated to this
application migration.

AWS plan and credit status have not been checked for account `470693845147`.
The earlier US$100 credit and service-enrollment notes referred to a different
account and do not apply here.

Docker Engine and Compose are installed. The image from commit `ffc748d` was
built on the host and passed PDF rendering plus non-root, read-only, liveness,
and static-asset smoke checks. Compose and Caddy are running in
`/etc/kanakkupro`; `/etc/kanakkupro/app.env` is root-owned mode 0600. Startup
completed the release checks and migrations; `/health/ready/` returns 200 against
Neon. The one-time runtime alert probe ID was cleared for migration, and billing
and subscription-enforcement flags remain off.

Name.com now has apex and `www` A records pointing to `3.24.79.35` with a
300-second TTL. Nameservers were left unchanged. Public DNS resolves both names
to the AWS host; Caddy issued certificates for both domains.
GitHub Actions `SERVICE_URL` now targets `https://kanakku.online`; manual public
readiness and backup-freshness checks passed on 2026-12-06.

## Provisioned host

The 2 GB Lightsail bundle is listed at US$12/month, before tax, snapshots and
other extras. This is a single-server deployment; it does not provide automatic
failover. See [AWS bundles](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-bundles.html).

Keep the existing Neon PostgreSQL database for this application-host migration.
Its endpoint identifies region `us-east-2`, while the Lightsail host is in
`ap-southeast-2`. Five warm `SELECT 1` samples from the app averaged about 187 ms;
the first command, including Django startup and database connection, took 1.97 s.
This is not a signed-in workflow benchmark. A database migration is a separate
operation and has not been performed. See [round-trip evidence](evidence/aws-db-roundtrip-2026-12-06.json).
Render remains suspended; keep it that way until the AWS HTTPS and authenticated
checks pass, then handle any rollback deliberately.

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
settings were transferred from the Render environment directly to the AWS host;
the downloaded export is restricted to owner-only access. Do not place secret
values in Git or the shared workspace.

## Verification status

The existing release/production-configuration suite previously passed 17 tests
and 22 subtests. The Compose file parsed successfully on the host. Image
`kanakkupro:ffc748d` was built from source commit `ffc748d`; Docker reported
image digest `sha256:2785c3e62e5059cf5e79edd3437a32a74ba48712ced3a39ee9f71e32f7661da9`.
The host smoke check verified PDF rendering, non-root startup, a read-only
container filesystem, liveness and collected static assets. Both Compose
services are running; the app's database-backed readiness probe returned HTTP
200. Public checks on 2026-12-06 returned HTTP 200 for `/`, `/accounts/login/`,
`/health/live/`, `/health/ready/` and a static CSS asset over verified HTTPS.
`www.kanakku.online` returns HTTP 301 to the apex over verified HTTPS. An
authenticated user journey has not been tested.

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

For an initial platform admin, set `SEED_ADMIN_EMAIL` and
`SEED_ADMIN_PASSWORD` in the protected environment before a release. Optionally
set `SEED_ADMIN_NAME` for the administrator's display name. The seed is
idempotent: it reuses an existing superuser without changing its password.
Startup creates a superuser when the email is new, or promotes a matching existing
account only when its current password matches. Existing superusers are reused;
their password is never reset from the environment. The configured email is
trusted and marked verified, but the new admin must still enroll in MFA. Remove
both bootstrap values after the first successful startup unless you specifically
need the recovery bootstrap to remain available. Never commit or share the
password.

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

Public DNS uses Name.com nameservers; AWS hosting does not require changing
nameservers to Route 53. The apex and `www` A records now point to the static
IPv4 `3.24.79.35`, each with a 300-second TTL. Other records and nameservers
were left unchanged.

Caddy obtains HTTPS certificates once DNS and ports 80/443 reach it. Both domains
now pass public HTTPS checks. Before onboarding, verify sign-in, CSRF-protected
forms, tenant switching and invoice PDF generation with an authenticated user.

Update availability probes and authorised billing callbacks to the new domain
only after HTTPS works. Retain one billing maintenance schedule and preserve
the webhook path until in-flight provider deliveries have been accounted for.
Do not enable payments or change entitlement enforcement as a side effect of
hosting migration. Complete existing paid-launch requirements separately.

Record the deployed image digest, health results, DNS values and rollback path.
Keep Render and its hostname available until propagation and authenticated checks
pass. DNS rollback points at the known working host; it does not undo migrations
or financial writes. Continue encrypted backups and monitoring throughout.
