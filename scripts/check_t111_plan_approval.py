#!/usr/bin/env python3
"""T111 offline signed saved-plan check; never authorizes or runs apply."""
import argparse
from datetime import datetime,timezone
import hashlib,json
from pathlib import Path
import subprocess,sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from assurance.plan_approval import PlanApprovalError,verify_plan_approval

def sha(path):
    h=hashlib.sha256()
    with Path(path).open("rb") as f:
        for part in iter(lambda:f.read(1<<20),b""):h.update(part)
    return h.hexdigest()

def main():
    parser=argparse.ArgumentParser(description="T111 plan hash and two signatures, no Azure access")
    for name in ("plan","review-1","review-1-sig","review-1-pubkey",
                 "review-1-fingerprint","review-1-principal-id",
                 "review-2","review-2-sig","review-2-pubkey",
                 "review-2-fingerprint","review-2-principal-id",
                 "change-id","tenant-id","subscription-id","root","operation",
                 "backend-resource-id","backend-state-key"):
        parser.add_argument("--"+name,required=True)
    a=parser.parse_args()
    try:
        if a.root not in ("foundation","workload"):raise PlanApprovalError("invalid root")
        git=subprocess.run(["git","-C",str(ROOT),"rev-parse","HEAD"],
            check=True,text=True,capture_output=True,timeout=5).stdout.strip()
        result=verify_plan_approval(
            plan_path=a.plan,
            review_paths=[a.review_1,a.review_2],
            signature_paths=[a.review_1_sig,a.review_2_sig],
            public_key_paths=[a.review_1_pubkey,a.review_2_pubkey],
            trusted_key_fingerprints=[a.review_1_fingerprint,a.review_2_fingerprint],
            trusted_reviewer_principal_ids=[a.review_1_principal_id,a.review_2_principal_id],
            expected_change_id=a.change_id,expected_git_commit=git,
            expected_provider_lock_sha256=sha(ROOT/"infra/terraform"/a.root/".terraform.lock.hcl"),
            expected_root=a.root,expected_operation=a.operation,
            expected_tenant_id=a.tenant_id,expected_subscription_id=a.subscription_id,
            expected_backend_resource_id=a.backend_resource_id,
            expected_backend_state_key=a.backend_state_key,
            now=datetime.now(timezone.utc),
        )
        print("T111_SAVED_PLAN_SIGNATURE_CHECK=PASS; APPLY_NOT_AUTHORIZED")
        print(json.dumps({"plan_sha256":result["plan_sha256"],"change_id":result["change_id"],
            "root":result["root"],"operation":result["operation"],"reviewers":2},sort_keys=True))
        return 0
    except (OSError,ValueError,subprocess.CalledProcessError):
        print("T111_SAVED_PLAN_SIGNATURE_CHECK=BLOCKED; APPLY_NOT_AUTHORIZED",file=sys.stderr)
        return 2

if __name__=="__main__":
    sys.exit(main())
