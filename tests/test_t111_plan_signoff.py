"""T111 synthetic plan SHA/signature verification; never a real Azure plan."""
import copy
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from assurance.plan_approval import PlanApprovalError, verify_plan_approval

SUB="11111111-1111-4111-8111-111111111111"
TENANT="22222222-2222-4222-8222-222222222222"
R1="33333333-3333-4333-8333-333333333333"
R2="44444444-4444-4444-8444-444444444444"
BACKEND="/subscriptions/"+SUB+"/resourceGroups/rg-tfstate/providers/Microsoft.Storage/storageAccounts/sttfstate"
def openssl(*args):
    return subprocess.run(["openssl",*args],check=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE).stdout

class TestTwoReviewerPlan(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir=Path(t.name)
        self.now=datetime(2026,11,26,12,tzinfo=timezone.utc)
        self.plan=self.dir/"workload.tfplan"
        self.plan.write_bytes(b"SYNTHETIC_PLAN_TEST_PAYLOAD_NOT_TERRAFORM\n")
        self.keys=[]
        for index in (1,2):
            key=self.dir/("reviewer"+str(index)+".pem")
            pub=self.dir/("reviewer"+str(index)+".pub")
            openssl("genpkey","-algorithm","ED25519","-out",str(key))
            openssl("pkey","-in",str(key),"-pubout","-out",str(pub))
            der=openssl("pkey","-pubin","-in",str(pub),"-pubout","-outform","DER")
            self.keys.append((key,pub,hashlib.sha256(der).hexdigest()))
        self.base={
            "schema":"backoffice-terraform-plan-review/v1",
            "kind":"signed-plan-review",
            "change_id":"CHG-20261126-INDEPENDENT-REVIEW",
            "git_commit":"a"*40,
            "tenant_id":TENANT,
            "subscription_id":SUB,
            "root":"workload",
            "operation":"apply",
            "backend_resource_id":BACKEND,
            "backend_state_key":"backoffice/nonprod/workload.tfstate",
            "provider_lock_sha256":"b"*64,
            "plan_sha256":hashlib.sha256(self.plan.read_bytes()).hexdigest(),
            "reviewed_at":"2026-11-26T11:30:00Z",
            "expires_at":"2026-11-27T12:00:00Z",
            "reviewer_principal_id":R1,
        }
        self.reviews=[copy.deepcopy(self.base),copy.deepcopy(self.base)]
        self.reviews[1]["reviewer_principal_id"]=R2
        self.sign()
    def sign(self):
        for i,(doc,rec) in enumerate(zip(self.reviews,self.keys)):
            raw=self.dir/("review"+str(i)+".json")
            raw.write_text(json.dumps(doc,sort_keys=True,separators=(",",":"))+"\n",encoding="utf-8")
            openssl("pkeyutl","-sign","-rawin","-inkey",str(rec[0]),"-in",str(raw),"-out",str(self.dir/("review"+str(i)+".sig")))
    def verify(self,**overrides):
        params={
            "plan_path":self.plan,
            "review_paths":[self.dir/"review0.json",self.dir/"review1.json"],
            "signature_paths":[self.dir/"review0.sig",self.dir/"review1.sig"],
            "public_key_paths":[self.keys[0][1],self.keys[1][1]],
            "trusted_key_fingerprints":[self.keys[0][2],self.keys[1][2]],
            "trusted_reviewer_principal_ids":[R1,R2],
            "expected_change_id":self.base["change_id"],
            "expected_git_commit":self.base["git_commit"],
            "expected_provider_lock_sha256":self.base["provider_lock_sha256"],
            "expected_root":"workload",
            "expected_operation":"apply",
            "expected_tenant_id":TENANT,
            "expected_subscription_id":SUB,
            "expected_backend_resource_id":BACKEND,
            "expected_backend_state_key":self.base["backend_state_key"],
            "now":self.now,
        }
        params.update(overrides)
        return verify_plan_approval(**params)
    def test_01_accept_two_independent_reviews_of_same_exact_binary(self):
        self.assertEqual(self.verify()["status"],"SIGNED_PLAN_HASH_MATCH_SYNTHETIC_TEST_ONLY")
    def test_02_reject_plan_changed_after_signing(self):
        self.plan.write_bytes(self.plan.read_bytes()+b"\x00")
        with self.assertRaises(PlanApprovalError): self.verify()
    def test_03_reject_wrong_backend_even_if_both_signers_agree(self):
        for doc in self.reviews:doc["backend_state_key"]="other.tfstate"
        self.sign()
        with self.assertRaises(PlanApprovalError):self.verify()
    def test_04_reject_wrong_target_subscription(self):
        for doc in self.reviews:doc["subscription_id"]="55555555-5555-4555-8555-555555555555"
        self.sign()
        with self.assertRaises(PlanApprovalError):self.verify()
    def test_05_reject_wrong_root_or_operation(self):
        for doc in self.reviews:doc["root"]="foundation";doc["operation"]="destroy"
        self.sign()
        with self.assertRaises(PlanApprovalError):self.verify()
    def test_06_reject_same_principal_id_even_with_separate_keys(self):
        self.reviews[1]["reviewer_principal_id"]=R1
        self.sign()
        with self.assertRaises(PlanApprovalError):self.verify()
    def test_07_reject_swapped_trust_anchor(self):
        with self.assertRaises(PlanApprovalError):
            self.verify(trusted_key_fingerprints=[self.keys[0][2]]*2)
    def test_08_reject_stale_or_expired_signoff(self):
        self.reviews[1]["expires_at"]="2026-11-26T11:50:00Z"
        self.sign()
        with self.assertRaises(PlanApprovalError):self.verify()
    def test_09_reject_unapproved_reviewer_identity(self):
        self.reviews[1]["reviewer_principal_id"]="55555555-5555-4555-8555-555555555555"
        self.sign()
        with self.assertRaises(PlanApprovalError):self.verify()
    def test_10_reject_wrong_approved_git_commit_or_provider_lock(self):
        for doc in self.reviews:doc["git_commit"]="f"*40;doc["provider_lock_sha256"]="f"*64
        self.sign()
        with self.assertRaises(PlanApprovalError):self.verify()
    def test_11_reject_missing_signature(self):
        (self.dir/"review1.sig").unlink()
        with self.assertRaises(PlanApprovalError):self.verify()

if __name__=="__main__":
    unittest.main()
