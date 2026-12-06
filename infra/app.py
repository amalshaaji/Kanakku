"""Lightsail host for the existing Docker Compose deployment."""

import aws_cdk as cdk
from aws_cdk import aws_lightsail as lightsail

app = cdk.App()
stack = cdk.Stack(app, "KanakkuProHost", termination_protection=True)

name = cdk.CfnParameter(
    stack,
    "InstanceName",
    default="kanakkupro",
    allowed_pattern=r"[a-z][a-z0-9-]{2,40}",
)
blueprint = cdk.CfnParameter(
    stack,
    "BlueprintId",
    description="Verified Linux blueprint ID in the target region",
)
bundle = cdk.CfnParameter(
    stack,
    "BundleId",
    description="Verified public-IPv4 Linux bundle ID (2 GB suggested)",
)
key = cdk.CfnParameter(
    stack,
    "KeyPairName",
    description="Existing Lightsail SSH key pair in the target region",
)
ssh = cdk.CfnParameter(
    stack,
    "OperatorCidr",
    description="Operator public IPv4 address with /32 suffix",
    allowed_pattern=r"(?:[0-9]{1,3}\.){3}[0-9]{1,3}/32",
    constraint_description="Supply a single operator IPv4 address followed by /32",
)
instance = lightsail.CfnInstance(
    stack,
    "Host",
    instance_name=name.value_as_string,
    blueprint_id=blueprint.value_as_string,
    bundle_id=bundle.value_as_string,
    key_pair_name=key.value_as_string,
    networking=lightsail.CfnInstance.NetworkingProperty(
        ports=[
            lightsail.CfnInstance.PortProperty(
                protocol="tcp",
                from_port=22,
                to_port=22,
                cidrs=[ssh.value_as_string],
            ),
            *[
                lightsail.CfnInstance.PortProperty(
                    protocol="tcp",
                    from_port=port,
                    to_port=port,
                    cidrs=["0.0.0.0/0"],
                )
                for port in (80, 443)
            ],
        ]
    ),
    tags=[cdk.CfnTag(key="Application", value="KanakkuPro")],
)
instance.apply_removal_policy(cdk.RemovalPolicy.RETAIN)
address = lightsail.CfnStaticIp(
    stack,
    "PublicAddress",
    static_ip_name=cdk.Fn.join("-", [name.value_as_string, "ip"]),
    attached_to=instance.ref,
)
address.apply_removal_policy(cdk.RemovalPolicy.RETAIN)
cdk.CfnOutput(stack, "PublicIpv4", value=address.attr_ip_address)
cdk.CfnOutput(stack, "HostName", value=instance.ref)
app.synth()
