#!/usr/bin/env python3
"""T110: fail-closed signature validation before any approved Azure plan.

Runs offline with two externally trusted public keys and two signed JSON
files. It never performs az login, ARM reads, plan, apply or destroy.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from assurance.asset_attestation import AttestationError, validate_bundle

def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def main():
    ap=argparse.ArgumentParser(description="Signed Foundation inventory pre-plan gate")
    for field in ("approval","approval-sig","approver-pubkey",
                  "observation","observation-sig","observer-pubkey",
                  "trusted-approver-fingerprint","trusted-observer-fingerprint"):
        ap.add_argument("--"+field,required=True)
    args=ap.parse_args()
    try:
        head=subprocess.run(["git","-C",str(ROOT),"rev-parse","HEAD"],
            check=True,capture_output=True,text=True,timeout=5).stdout.strip()
        result=validate_bundle(
            approval_path=args.approval,
            approval_sig_path=args.approval_sig,
            approver_pubkey_path=args.approver_pubkey,
            observation_path=args.observation,
            observation_sig_path=args.observation_sig,
            observer_pubkey_path=args.observer_pubkey,
            trusted_approver_fingerprint=args.trusted_approver_fingerprint,
            trusted_observer_fingerprint=args.trusted_observer_fingerprint,
            current_commit=head,
            foundation_lock_sha256=sha256_file(ROOT/"infra/terraform/foundation/.terraform.lock.hcl"),
            workload_lock_sha256=sha256_file(ROOT/"infra/terraform/workload/.terraform.lock.hcl"),
            now=datetime.now(timezone.utc),
        )
        print("T110_SIGNED_ASSET_PREFLIGHT=PASS")
        print(json.dumps({
            "change_id":result["change_id"],
            "approval_payload_sha256":result["approval_payload_sha256"],
            "observation_payload_sha256":result["observation_payload_sha256"],
            "actual_arm_read":"NOT_EXECUTED_BY_THIS_TOOL",
        },sort_keys=True))
    except (AttestationError,OSError,ValueError,subprocess.CalledProcessError):
        print("T110_SIGNED_ASSET_PREFLIGHT=BLOCKED; Azure plan/apply NOT AUTHORIZED",file=sys.stderr)
        return 2
    return 0

if __name__=="__main__":
    sys.exit(main())
