"""Synthetic contract tests only; these do NOT execute any real SUT."""
from __future__ import annotations

import copy
import hashlib
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from assurance.t114_evidence_gate import (
    SCHEMA, WORKER_CONTRACTS, evaluate_envelope, load_json_strict
)

ROOT = Path(__file__).resolve().parents[1]


def registry():
    p = subprocess.run(["node", str(ROOT / "scripts/export_t114_case_registry.mjs")],
                       capture_output=True, text=True, check=True)
    return json.loads(p.stdout)


def actor_event(reg, op, status, result="DENIED", authorized=False, profile="PC_CHROMIUM"):
    case = next(c for c in reg["entries"] if c["group"] == "T107" and
                c["actor_id"] == "ACT-01" and c["profile"] == profile and c["operation"] == op)
    return {
        "case_id": case["case_id"], "category": "ACTOR_API", "result": result,
        "http_status": status, "currently_authorized": authorized,
        "restricted_content_bytes": 0, "metadata_items": 0,
        "side_effect_count": 0, "existence_hint": False,
        "cursor_exposed": False, "duplicate_business_outputs": 0,
        "trace_sha256": hashlib.sha256(case["case_id"].encode()).hexdigest(),
    }


def worker_event(case_id):
    return {
        "case_id": case_id, "category": "WORKER_REFERENCE",
        "result": WORKER_CONTRACTS[case_id], "http_status": None,
        "currently_authorized": False, "restricted_content_bytes": 0,
        "metadata_items": 0, "side_effect_count": 0,
        "existence_hint": False, "cursor_exposed": False,
        "duplicate_business_outputs": 0,
        "trace_sha256": hashlib.sha256(case_id.encode()).hexdigest(),
    }


def envelope(reg, events=None):
    return {
        "schema":SCHEMA, "origin":"SYNTHETIC_REFERENCE",
        "run_id":"SYN-20261127-001", "case_catalog_sha256":reg["entries_sha256"],
        "source_commit":None, "source_binding":"NOT_VERIFIED",
        "policy_approval":"NOT_APPROVED", "actor_mapping_approval":"NOT_APPROVED",
        "environment_approval":"NOT_APPROVED",
        "events": events if events is not None else [actor_event(reg,"NO_API_BEARER_DENIED",401)],
    }


class EvidenceContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reg=registry()

    def eval(self, msg, reg=None):
        return evaluate_envelope(msg,reg if reg is not None else self.reg)

    def reject(self, change, reason):
        x=copy.deepcopy(envelope(self.reg)); change(x)
        self.assertEqual(self.eval(x)["reason"],reason)

    def test_01_missing_evidence_fail_closed(self):
        self.assertEqual(self.eval(None)["reason"],"NO_OBSERVATION_EVIDENCE_PROVIDED")

    def test_02_valid_synthetic_denial_is_never_sut_pass(self):
        r=self.eval(envelope(self.reg))
        self.assertEqual(r["evidence_gate"],"SYNTHETIC_ENVELOPE_CONSISTENT")
        self.assertEqual(r["real_sut_execution"],"NOT_EXECUTED")
        self.assertFalse(r["accepted_for_release"])
        self.assertEqual(r["formal_st_approval"],"0/20")

    def test_03_valid_synthetic_foreign_denial(self):
        r=self.eval(envelope(self.reg,[actor_event(self.reg,"FOREIGN_IDOR_DENIED",403)]))
        self.assertEqual(r["validated_events"],1)

    def test_04_valid_synthetic_revoked_denial_with_404(self):
        r=self.eval(envelope(self.reg,[actor_event(self.reg,"REVOKED_ACL_DENIED",404)]))
        self.assertEqual(r["validated_events"],1)

    def test_05_valid_conditional_own_read_still_not_execution(self):
        e=actor_event(self.reg,"OWN_DOCUMENT_USER_DELEGATED",200,"AUTHORIZED_REFERENCE",True)
        self.assertEqual(self.eval(envelope(self.reg,[e]))["real_sut_execution"],"NOT_EXECUTED")

    def test_06_all_worker_fault_ids_are_shape_consistent(self):
        entries=[worker_event(k) for k in WORKER_CONTRACTS]
        r=self.eval(envelope(self.reg,entries))
        self.assertEqual(r["case_groups"]["WORKER"],len(WORKER_CONTRACTS))

    def test_07_mixed_actor_and_worker_sources_remain_synthetic(self):
        events=[actor_event(self.reg,"NO_API_BEARER_DENIED",401),worker_event("T114-WR-STALE_EPOCH")]
        r=self.eval(envelope(self.reg,events))
        self.assertEqual(r["case_groups"],{"T107":1,"WORKER":1})

    def test_08_reject_catalog_digest_tamper(self):
        self.reject(lambda x:x.update(case_catalog_sha256="0"*64),"CATALOG_SHA256_MISMATCH")

    def test_09_reject_registry_digest_tamper(self):
        reg=copy.deepcopy(self.reg);reg["entries_sha256"]="0"*64
        self.assertEqual(self.eval(envelope(self.reg),reg)["reason"],
                         "SOURCE_DERIVED_CASE_REGISTRY_UNVERIFIED_OR_INVALID")

    def test_10_reject_registry_actor_id_tamper(self):
        reg=copy.deepcopy(self.reg); reg["entries"][0]["actor_id"]="ACT-99"
        self.assertEqual(self.eval(envelope(self.reg),reg)["evidence_gate"],"BLOCKED")

    def test_11_reject_unapproved_extra_field_raw_token(self):
        self.reject(lambda x:x["events"][0].update(raw_token="eyXXXX"),"EVENT_SCHEMA_OR_UNAPPROVED_FIELDS")

    def test_12_reject_unapproved_envelope_field(self):
        self.reject(lambda x:x.update(tenant_id="SENSITIVE"),"ENVELOPE_SCHEMA_OR_UNAPPROVED_FIELDS")

    def test_13_reject_synthetic_claim_of_source_commit(self):
        self.reject(lambda x:x.update(source_commit="a"*40),"SYNTHETIC_CANNOT_CLAIM_APPROVAL_OR_SOURCE")

    def test_14_reject_synthetic_policy_approval(self):
        self.reject(lambda x:x.update(policy_approval="APPROVED_CLAIM"),"SYNTHETIC_CANNOT_CLAIM_APPROVAL_OR_SOURCE")

    def test_15_reject_synthetic_environment_approval(self):
        self.reject(lambda x:x.update(environment_approval="APPROVED_CLAIM"),"SYNTHETIC_CANNOT_CLAIM_APPROVAL_OR_SOURCE")

    def test_16_reject_synthetic_actor_mapping_approval(self):
        self.reject(lambda x:x.update(actor_mapping_approval="APPROVED_CLAIM"),"SYNTHETIC_CANNOT_CLAIM_APPROVAL_OR_SOURCE")

    def test_17_reject_foreign_200(self):
        self.reject(lambda x:x["events"][0].update(http_status=200),"DENIED_API_RESPONSE_LEAK_OR_STATUS_MISMATCH")

    def test_18_reject_unauthorized_metadata(self):
        self.reject(lambda x:x["events"][0].update(metadata_items=1),"DENIED_API_RESPONSE_LEAK_OR_STATUS_MISMATCH")

    def test_19_reject_existence_hint(self):
        self.reject(lambda x:x["events"][0].update(existence_hint=True),"DENIED_API_RESPONSE_LEAK_OR_STATUS_MISMATCH")

    def test_20_reject_cursor_exposure(self):
        self.reject(lambda x:x["events"][0].update(cursor_exposed=True),"DENIED_API_RESPONSE_LEAK_OR_STATUS_MISMATCH")

    def test_21_reject_unauthorized_content(self):
        self.reject(lambda x:x["events"][0].update(restricted_content_bytes=1),"UNAUTHORIZED_EFFECT_OR_DATA_LEAK")

    def test_22_reject_side_effect(self):
        self.reject(lambda x:x["events"][0].update(side_effect_count=1),"UNAUTHORIZED_EFFECT_OR_DATA_LEAK")

    def test_23_reject_duplicate_business_output(self):
        self.reject(lambda x:x["events"][0].update(duplicate_business_outputs=1),"UNAUTHORIZED_EFFECT_OR_DATA_LEAK")

    def test_24_reject_forged_own_200_without_authorization(self):
        e=actor_event(self.reg,"OWN_DOCUMENT_USER_DELEGATED",200,"AUTHORIZED_REFERENCE",False)
        self.assertEqual(self.eval(envelope(self.reg,[e]))["reason"],"CONDITIONAL_OWN_DOCUMENT_AUTHORIZATION_MISMATCH")

    def test_25_reject_duplicate_events(self):
        self.reject(lambda x:x["events"].append(copy.deepcopy(x["events"][0])),"DUPLICATE_OR_INVALID_CASE_ID")

    def test_26_reject_unknown_case(self):
        self.reject(lambda x:x["events"][0].update(case_id="T107-ACT-99-NO_API_BEARER_DENIED"),"ACTOR_CASE_NOT_IN_APPROVED_DESIGN_SUBSET")

    def test_27_reject_T97_event_as_api_observation(self):
        self.reject(lambda x:x["events"][0].update(case_id="T97-ACT-01-FOREIGN_DIRECT_IDOR"),"ACTOR_CASE_NOT_IN_APPROVED_DESIGN_SUBSET")

    def test_28_reject_fake_worker_outcome(self):
        x=envelope(self.reg,[worker_event("T114-WR-STALE_EPOCH")])
        x["events"][0]["result"]="COMMITTED"
        self.assertEqual(self.eval(x)["reason"],"WORKER_FAULT_INVARIANT_VIOLATION")

    def test_29_reject_bool_as_nonnegative_int(self):
        self.reject(lambda x:x["events"][0].update(side_effect_count=False),"INVALID_METRICS_OR_BOOLEAN_FLAGS")

    def test_30_reject_invalid_trace_sha(self):
        self.reject(lambda x:x["events"][0].update(trace_sha256="fake"),"TRACE_DIGEST_FORMAT")

    def test_31_reject_empty_event_list(self):
        self.reject(lambda x:x.update(events=[]),"EVENT_COUNT_INVALID")

    def test_32_reject_wrong_run_origin(self):
        self.reject(lambda x:x.update(run_id="OBS-20261127-001"),"RUN_ID_ORIGIN_MISMATCH")

    def test_33_reject_nonprod_claim_without_commit(self):
        x=envelope(self.reg)
        x.update(origin="NONPROD_OBSERVATION_CLAIM",run_id="OBS-20261127-001")
        self.assertEqual(self.eval(x)["reason"],"OBSERVATION_SOURCE_COMMIT_REQUIRED")

    def test_34_unverified_real_claim_can_never_be_approved_by_gate(self):
        x=envelope(self.reg)
        x.update(origin="NONPROD_OBSERVATION_CLAIM",run_id="OBS-20261127-001",source_commit="c"*40,
                 source_binding="SOURCE_BYTES_VERIFIED_OFFLINE",policy_approval="APPROVED_CLAIM",
                 actor_mapping_approval="APPROVED_CLAIM",environment_approval="APPROVED_CLAIM")
        r=self.eval(x)
        self.assertEqual(r["evidence_gate"],"INDEPENDENT_ATTESTATION_AND_ST_REVIEW_REQUIRED")
        self.assertEqual(r["real_sut_execution"],"UNVERIFIED_CLAIM")
        self.assertFalse(r["accepted_for_release"])

    def test_35_real_claim_missing_policy_refused(self):
        x=envelope(self.reg)
        x.update(origin="NONPROD_OBSERVATION_CLAIM",run_id="OBS-20261127-001",source_commit="c"*40,
                 source_binding="SOURCE_BYTES_VERIFIED_OFFLINE",environment_approval="APPROVED_CLAIM")
        self.assertEqual(self.eval(x)["reason"],"CLAIMED_OBSERVATION_PRECONDITIONS_MISSING")

    def test_36_reject_duplicate_json_keys(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"x.json"; p.write_text('{"schema":"x","schema":"y"}')
            with self.assertRaises(ValueError): load_json_strict(p)

    def test_37_reject_nonfinite_json(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"x.json"; p.write_text('{"value":NaN}')
            with self.assertRaises(ValueError): load_json_strict(p)

    def test_38_reject_oversize_json(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"x.json"; p.write_bytes(b'x'*3000001)
            with self.assertRaises(ValueError): load_json_strict(p)

    def test_39_nonprod_claim_invalid_digest_commit(self):
        x=envelope(self.reg)
        x.update(origin="NONPROD_OBSERVATION_CLAIM",run_id="OBS-20261127-001",source_commit="notsha")
        self.assertEqual(self.eval(x)["reason"],"SOURCE_COMMIT_FORMAT")

    def test_40_reject_worker_http_status(self):
        x=envelope(self.reg,[worker_event("T114-WR-STALE_EPOCH")])
        x["events"][0]["http_status"]=200
        self.assertEqual(self.eval(x)["reason"],"WORKER_EVENT_CATEGORY_OR_HTTP")

    def test_41_reject_unhashable_origin_without_crash(self):
        x=envelope(self.reg); x["origin"]=["SYNTHETIC_REFERENCE"]
        self.assertEqual(self.eval(x)["reason"],"UNSUPPORTED_EVIDENCE_ORIGIN")

    def test_42_reject_unhashable_registry_group_without_crash(self):
        reg=copy.deepcopy(self.reg);reg["entries"][0]["group"]=["T97"]
        self.assertEqual(self.eval(envelope(self.reg),reg)["reason"],
                         "SOURCE_DERIVED_CASE_REGISTRY_UNVERIFIED_OR_INVALID")

    def test_43_reject_wrong_group_counts_even_with_valid_sha(self):
        reg=copy.deepcopy(self.reg)
        reg["entries"][0]["group"]="T107"
        reg["entries"][0]["case_id"]="T107-"+reg["entries"][0]["case_id"].split("-",1)[1]
        reg["entries_sha256"]=hashlib.sha256(json.dumps(reg["entries"],separators=(",",":"),ensure_ascii=False).encode()).hexdigest()
        self.assertEqual(self.eval(envelope(self.reg),reg)["evidence_gate"],"BLOCKED")

    def test_44_reject_empty_registry(self):
        self.assertEqual(self.eval(envelope(self.reg),{})["evidence_gate"],"BLOCKED")


if __name__ == '__main__':
    unittest.main()
