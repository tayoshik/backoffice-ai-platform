#!/usr/bin/env python3
"""Offline IPAM sanity check for Terraform example ONLY; not an Azure plan."""
from __future__ import annotations

import ipaddress
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "infra/terraform/foundation/terraform.tfvars.example"

NAMES = {
    "subnet_appgw_cidr": 24,
    "subnet_app_integration_cidr": 26,
    "subnet_private_endpoints_cidr": 27,
    "subnet_container_apps_cidr": 23,
    "firewall_subnet_cidr": 26,
}
RFC1918 = tuple(
    ipaddress.IPv4Network(v)
    for v in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
)

def parse_example(text: str) -> dict[str, str]:
    pairs = re.findall(r'(?m)^\s*([a-z][a-z0-9_]*)\s*=\s*"([^"]*)"\s*$', text)
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("DUPLICATE_EXAMPLE_KEY:" + key)
        result[key] = value
    return result

def validate_sample(text: str) -> tuple[int, int]:
    config = parse_example(text)
    if config.get("approval_reference") != "":
        raise ValueError("EXAMPLE_MUST_NOT_CONTAIN_APPROVAL")
    required = {"vnet_cidr", *NAMES}
    if not required <= config.keys():
        raise ValueError("MISSING_NETWORK_INPUT")
    root = ipaddress.ip_network(config["vnet_cidr"], strict=True)
    if not isinstance(root, ipaddress.IPv4Network):
        raise ValueError("ONLY_IPV4_SUPPORTED")
    if not any(root.subnet_of(rfc1918) for rfc1918 in RFC1918):
        raise ValueError("VNET_NOT_PRIVATE_RFC1918")
    subnets = {}
    for name, max_prefix in NAMES.items():
        net = ipaddress.ip_network(config[name], strict=True)
        if not isinstance(net, ipaddress.IPv4Network):
            raise ValueError("ONLY_IPV4_SUPPORTED")
        if net.prefixlen > max_prefix:
            raise ValueError("SUBNET_TOO_SMALL:" + name)
        if not net.subnet_of(root):
            raise ValueError("SUBNET_OUTSIDE_VNET:" + name)
        for prior, candidate in subnets.items():
            if candidate.overlaps(net):
                raise ValueError("OVERLAPPING_SUBNETS:" + prior + ":" + name)
        subnets[name] = net
    return 1, len(subnets)

def main() -> None:
    networks, subnets = validate_sample(EXAMPLE.read_text(encoding="utf-8"))
    print(f"TF_EXAMPLE_NETWORK_CHECK=PASS; VNETS={networks}; SUBNETS={subnets}")
    print("TF_AZURE_PLAN=NOT_EXECUTED")
    print("TF_AZURE_DEPLOYMENT=NOT_VERIFIED")

if __name__ == "__main__":
    main()
