# Existing Lightsail host adoption

Status: configuration prepared from AWS read-only inspection on 2026-12-07.
No ownership transfer, Terraform import, or apply has occurred.

Account 470693845147, region ap-southeast-2. CloudFormation stack
`KanakkuProHost` is CREATE_COMPLETE with termination protection enabled.
`Host` owns instance `kanakkupro`; `PublicAddress` owns `kanakkupro-ip`
(3.24.79.35), attached to that instance. Both have DeletionPolicy Retain.
The live template does not set UpdateReplacePolicy. Its outputs have no exports.
The existing CDK scaffold is not the deployed stack template.

## Scope and limitations

This configuration covers the existing instance, static IP and attachment.
It does not manage Neon, DNS, SSH key material, application secrets or deployment.
Live metadata options require tokens, enable the endpoint, use hop limit 2,
and disable metadata IPv6. The instance resource's documented schema does not
expose these settings; preserve and check them separately.

The public-ports resource has no documented importer. Firewall adoption is a
separate reviewed operation; its API replaces the full rule set. Current ingress:
TCP 22 from 223.185.26.39/32; TCP 80/443 from 0.0.0.0/0; no IPv6 ingress.
Do not apply a default firewall configuration during import.

## Required sequence

1. Install Terraform and authenticate its AWS provider with temporary credentials
   for the expected account. AWS MCP authentication does not automatically
   authenticate a local Terraform process.
2. Run `terraform init`, `terraform fmt -check`, and `terraform validate`.
   Commit the generated `.terraform.lock.hcl`. Protect local state and plan files;
   choose a backed-up, access-controlled state location before the transfer.
3. Run `terraform plan -out=adoption.tfplan`, then
   `terraform show adoption.tfplan`. Expected result: three imports and zero
   infrastructure additions, updates, replacements or deletions. Stop on any
   discrepancy, including add-on or tag drift. This plan does not transfer ownership.
4. Export the exact live CloudFormation template, resource inventory and parameters
   to a protected operator location. Freeze CDK/CloudFormation deployments.
   Recheck both retention policies and physical resource IDs immediately before
   transferring. Confirm the chosen detach procedure retains both resources and
   preserves the IP attachment. Do not execute stack deletion as a shortcut.
5. Only after the import plan is valid and retention procedure is reviewed,
   release CloudFormation ownership. The physical resources must survive.
   Recheck host identity, IP attachment, firewall, metadata options and HTTPS.
6. Re-plan the imports against the retained resources. Apply only an import-only
   plan. Immediately run a normal plan and require no changes. Securely back up
   state before enabling Terraform changes.

If credentials, validation or the import plan fail, leave CloudFormation in
control. If detachment succeeds but import fails, keep the resources running,
freeze all mutation and repair the import; never create replacements. Do not
redeploy the old stack template against retained physical names.

## Verification pending

Terraform 1.17.3 is installed in `~/.local/bin`; its official SHA-256 checksum
was verified. Initialization installed signed AWS provider 6.75.0 and generated
`.terraform.lock.hcl`. `terraform validate` and `terraform fmt -check` passed.
Local AWS profile `kanakkupro` authenticated to account 470693845147.
The saved import preview `adoption.tfplan` passed: **3 to import, 0 to add,
0 to change, 0 to destroy**. No apply was run. Re-plan after ownership transfer;
the current preview is not authorization to apply while CloudFormation owns
the resources. Post-import zero-change planning remains pending.
CloudFormation still owns both resources. No production changes were performed.

References:
- https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/lightsail_instance
- https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/lightsail_static_ip
- https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/lightsail_static_ip_attachment
- https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/lightsail_instance_public_ports
