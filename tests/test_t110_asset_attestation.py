"""T110 test-first signed asset read-only inventory validation. Synthetic keys only."""
import copy
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from assurance.asset_attestation import AttestationError, validate_bundle

CID="11111111-1111-4111-8111-111111111111"
TID="22222222-2222-4222-8222-222222222222"
PFX=f"/subscriptions/{CID}/resourceGroups/rg-backoffice"
VNET=PFX+"/providers/Microsoft.Network/virtualNetworks/vnet-backoffice"
FW=PFX+"/providers/Microsoft.Network/azureFirewalls/fw-backoffice"
RT=PFX+"/providers/Microsoft.Network/routeTables/rt-backoffice"
def run(*args):
    return subprocess.run(args,check=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE).stdout

class TestSignedFoundationAssets(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.now=datetime(2026,11,26,12,0,0,tzinfo=timezone.utc)
        self.keys=[]
        for name in ("approver","observer"):
            key=self.root/(name+".key")
            pub=self.root/(name+".pub")
            run("openssl","genpkey","-algorithm","ED25519","-out",str(key))
            run("openssl","pkey","-in",str(key),"-pubout","-out",str(pub))
            der=run("openssl","pkey","-pubin","-in",str(pub),"-pubout","-outform","DER")
            self.keys.append((key,pub,hashlib.sha256(der).hexdigest()))
        subnets={}
        for name,delg in (
            ("app_integration","Microsoft.Web/serverFarms"),
            ("container_apps","Microsoft.App/environments"),
            ("private_endpoints","NONE"),
            ("app_gateway","NONE"),
        ):
            subnets[name]={
                "id":VNET+"/subnets/snet-"+name.replace("_","-"),
                "nsg_id":PFX+"/providers/Microsoft.Network/networkSecurityGroups/nsg-"+name if name in ("app_integration","container_apps") else "NONE",
                "route_table_id":RT if name in ("app_integration","container_apps") else "NONE",
                "delegation":delg,
            }
        self.inventory={
            "resource_group_id":PFX,
            "vnet_id":VNET,
            "subnets":subnets,
            "route_table":{
                "id":RT,
                "default_route":{
                    "address_prefix":"0.0.0.0/0",
                    "next_hop_type":"VirtualAppliance",
                    "next_hop_ip":"10.0.0.4",
                },
            },
            "firewall":{"id":FW,"private_ip":"10.0.0.4"},
            "storage":{"id":PFX+"/providers/Microsoft.Storage/storageAccounts/stbackoffice","public_network_access":"Disabled","shared_key_enabled":False},
            "vault":{"id":PFX+"/providers/Microsoft.KeyVault/vaults/kv-backoffice","public_network_access":"Disabled"},
            "log_analytics_id":PFX+"/providers/Microsoft.OperationalInsights/workspaces/law-backoffice",
        }
        self.approval={
            "schema":"backoffice-foundation-attestation/v1",
            "kind":"approved-foundation-inventory",
            "change_id":"CHG-20261126-APPROVED-EXAMPLE",
            "git_commit":"a"*40,
            "tenant_id":TID,
            "subscription_id":CID,
            "foundation_lock_sha256":"b"*64,
            "workload_lock_sha256":"c"*64,
            "expires_at":"2026-11-27T12:00:00Z",
            "approved_observer_principal_id":"33333333-3333-4333-8333-333333333333",
            "inventory":copy.deepcopy(self.inventory),
        }
        self.observed={
            "schema":"backoffice-foundation-attestation/v1",
            "kind":"arm-observer-inventory",
            "change_id":self.approval["change_id"],
            "git_commit":self.approval["git_commit"],
            "tenant_id":TID,
            "subscription_id":CID,
            "observed_at":"2026-11-26T11:00:00Z",
            "observer_principal_id":"33333333-3333-4333-8333-333333333333",
            "source":"ARM_READ_ONLY_INDEPENDENT",
            "inventory":copy.deepcopy(self.inventory),
        }
        self.write_pair()
    def write_pair(self):
        for doc,key,name in ((self.approval,self.keys[0][0],"approval"),(self.observed,self.keys[1][0],"observation")):
            payload=self.root/(name+".json")
            payload.write_text(json.dumps(doc,sort_keys=True,separators=(",",":"),ensure_ascii=True)+"\n",encoding="utf8")
            run("openssl","pkeyutl","-sign","-rawin","-inkey",str(key),"-in",str(payload),"-out",str(self.root/(name+".sig")))
    def verify(self):
        return validate_bundle(
            approval_path=self.root/"approval.json",
            approval_sig_path=self.root/"approval.sig",
            approver_pubkey_path=self.keys[0][1],
            observation_path=self.root/"observation.json",
            observation_sig_path=self.root/"observation.sig",
            observer_pubkey_path=self.keys[1][1],
            trusted_approver_fingerprint=self.keys[0][2],
            trusted_observer_fingerprint=self.keys[1][2],
            current_commit="a"*40,
            foundation_lock_sha256="b"*64,
            workload_lock_sha256="c"*64,
            now=self.now,
        )
    def test_01_accept_two_independent_signatures_matching_inventory(self):
        self.assertEqual(self.verify()["status"],"ATTESTED_MATCH_SYNTHETIC_TEST_ONLY")
    def test_02_reject_unsigned_mutated_approval(self):
        (self.root/"approval.json").write_text((self.root/"approval.json").read_text().replace("10.0.0.4","10.0.0.5"))
        with self.assertRaises(AttestationError): self.verify()
    def test_03_reject_mismatched_trust_anchor(self):
        self.keys[1]=(self.keys[1][0],self.keys[0][1],self.keys[1][2])
        with self.assertRaises(AttestationError): self.verify()
    def test_04_reject_unauthorized_next_hop(self):
        self.observed["inventory"]["route_table"]["default_route"]["next_hop_ip"]="10.0.0.8"
        self.write_pair()
        with self.assertRaises(AttestationError): self.verify()
    def test_05_reject_scope_confusion(self):
        self.observed["tenant_id"]="44444444-4444-4444-8444-444444444444"
        self.write_pair()
        with self.assertRaises(AttestationError): self.verify()
    def test_06_reject_stale_snapshot(self):
        self.observed["observed_at"]="2026-11-24T11:00:00Z"
        self.write_pair()
        with self.assertRaises(AttestationError): self.verify()
    def test_07_reject_wrong_commit(self):
        self.approval["git_commit"]="f"*40
        self.write_pair()
        with self.assertRaises(AttestationError): self.verify()
    def test_08_reject_wrong_lockfile_hash(self):
        self.approval["foundation_lock_sha256"]="f"*64
        self.write_pair()
        with self.assertRaises(AttestationError): self.verify()
    def test_09_reject_duplicate_json_keys(self):
        text=(self.root/"observation.json").read_text()
        text=text.replace('"kind":"arm-observer-inventory",','"kind":"arm-observer-inventory","kind":"arm-observer-inventory",')
        (self.root/"observation.json").write_text(text)
        with self.assertRaises(AttestationError): self.verify()
    def test_11_reject_unapproved_observer_identity_even_when_resigned(self):
        self.observed["observer_principal_id"]="55555555-5555-4555-8555-555555555555"
        self.write_pair()
        with self.assertRaises(AttestationError): self.verify()

    def test_12_reject_missing_approved_observer_identity_even_when_resigned(self):
        self.approval.pop("approved_observer_principal_id")
        self.write_pair()
        with self.assertRaises(AttestationError): self.verify()

    def test_10_reject_missing_signature(self):
        (self.root/"observation.sig").unlink()
        with self.assertRaises(AttestationError): self.verify()

if __name__ == "__main__":
    unittest.main()
