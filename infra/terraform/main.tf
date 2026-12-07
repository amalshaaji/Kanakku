terraform {
  required_version = ">= 1.5, < 2.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.42"
    }
  }
}

provider "aws" {
  region              = "ap-southeast-2"
  allowed_account_ids = ["470693845147"]
}

resource "aws_lightsail_instance" "host" {
  name              = "kanakkupro"
  availability_zone = "ap-southeast-2a"
  blueprint_id      = "ubuntu_24_04"
  bundle_id         = "small_3_2"
  key_pair_name     = "kanakkupro-host-key4"
  ip_address_type   = "dualstack"
  tags              = { Application = "KanakkuPro" }

  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_lightsail_static_ip" "public" {
  name = "kanakkupro-ip"
  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_lightsail_static_ip_attachment" "host" {
  static_ip_name = aws_lightsail_static_ip.public.name
  instance_name  = aws_lightsail_instance.host.name
  lifecycle {
    prevent_destroy = true
  }
}

# This provider resource has no documented importer. Keep it out of the
# initial import plan; adopt it separately only after reviewing its API behavior.
# Live rules: TCP 22 from 223.185.26.39/32; TCP 80 and 443 from 0.0.0.0/0.
# IPv6 ingress is empty. Do not infer IPv6 rules from the dualstack setting.

output "public_ipv4" {
  value = aws_lightsail_static_ip.public.ip_address
}
