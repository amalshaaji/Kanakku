# KanakkuPro CDK host scaffold

This stack implements the existing [Lightsail migration plan](../docs/aws-migration.md):
one Linux instance and an attached static IPv4, with public HTTP/HTTPS and SSH
restricted to one operator IPv4. Neon stays external. Port 10000 is not public.
The stack is termination-protected and both resources are retained on deletion
or replacement; retained resources continue to incur charges until removed.

## Local setup and synthesis

```bash
cd infra
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
npm install --ignore-scripts
npm run synth
```

Synthesis needs no AWS credentials or production secrets. The Python CDK
packages and CLI are isolated from application dependencies.

## Deployment inputs

The live host is in account `470693845147`, region `ap-southeast-2`, under the
CloudFormation stack `KanakkuProHost`. It uses Ubuntu 24.04, bundle `small_3_2`,
static IPv4 `3.24.79.35`, and Lightsail key pair `kanakkupro-host-key4`.

The live stack was created directly through CloudFormation. The `app.py` CDK
scaffold has not been synthesized or adopted by that stack. Do not run CDK deploy
against `KanakkuProHost` until its synthesized template and logical resource IDs
are reconciled with the live stack; otherwise CloudFormation may replace or orphan
the host. The account and region are confirmed, but this workspace still lacks npm
and the CDK Python package needed to synthesize the scaffold.

## Application installation

This scaffold provisions the host; it does not install or start the application.
Follow the migration runbook to install Docker/Compose, copy `deploy/aws/compose.yaml`
and `deploy/aws/Caddyfile`, transfer production settings privately into
`/etc/kanakkupro/app.env` (0600), and select a tested immutable image through
`KANAKKUPRO_IMAGE`. Preserve existing MFA keys and database credentials.
No credentials or runtime secrets belong in CDK parameters or user data.

Verify container health and release migrations before DNS cutover. Use PublicIpv4
for the apex DNS record at the existing provider and verify Caddy HTTPS. Configure
backups, monitoring and the single billing maintenance schedule per the runbook.
This is a single host without automatic failover; CloudFormation completion does
not establish application readiness. No DNS, database or billing changes are made
by this stack.

## Verification status

Python syntax was checked locally. Full CDK synthesis has not run: the current
workspace environment has no npm or aws-cdk-lib installation. Run the setup and
synthesis commands above before deployment, and commit the generated npm lockfile.
