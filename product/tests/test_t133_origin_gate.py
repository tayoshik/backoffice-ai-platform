"""T133 deterministic trust-boundary tests: NO AZURE and NO RELEASE."""
import dataclasses
import unittest
from boai.defender_origin_gate import OriginBinding, evaluate_origin, audit_iam_snapshot

NOW = 1795741200.0  # synthetic UTC fixture time independent of wall clock
SUB = "11111111-1111-4111-8111-111111111111"
WS = "22222222-2222-4222-8222-222222222222"
TOPIC = f"/subscriptions/{SUB}/resourceGroups/rg1/providers/Microsoft.EventGrid/topics/results"
DEFENDER = f"/subscriptions/{SUB}/resourceGroups/rg1/providers/Microsoft.Storage/storageAccounts/blobacct1/providers/Microsoft.Security/DefenderForStorageSettings/current"
QUEUE = f"/subscriptions/{SUB}/resourceGroups/rg1/providers/Microsoft.ServiceBus/namespaces/ns1/queues/scan-results"
ACCOUNT = f"/subscriptions/{SUB}/resourceGroups/rg1/providers/Microsoft.Storage/storageAccounts/blobacct1"


def baseline():
    binding = OriginBinding(
        account="blobacct1", container="quarantine", blob_id="file0001",
        etag='"0xABCDEF0123456789"', content_sha256="a" * 64,
        correlation_id="corr0001", scan_finished_utc="2026-11-27T00:59:00Z",
        topic_resource_id=TOPIC, defender_resource_id=DEFENDER,
        workspace_id=WS, subscription_id=SUB)
    t132 = {"state": "MATCHED_UNATTESTED", "document_state": "PENDING_SCAN",
            "publisher_attested": False, "document_release_authorized": False}
    log = {"Type": "StorageMalwareScanningResults", "StorageAccountName": "blobacct1",
           "ScannedObjectUri": binding.blob_uri, "ScannedObjectEtag": "0xabcdef0123456789",
           "CorrelationId": "corr0001", "ScanFinishedTimeUtc": "2026-11-27T00:59:00+00:00",
           "ScanResultType": "No Threat Found", "TimeGenerated": "2026-11-27T01:00:00Z",
           "_ResourceId": DEFENDER, "_SubscriptionId": SUB, "TenantId": WS}
    return binding, t132, log


class OriginGateTests(unittest.TestCase):
    def setUp(self):
        self.binding, self.t132, self.log = baseline()

    def check(self, state, *, row=None, t132=None, binding=None, rows=None, now=NOW):
        if rows is None:
            rows = [self.log if row is None else row]
        result = evaluate_origin(self.binding if binding is None else binding,
                                 self.t132 if t132 is None else t132, rows, now=now)
        self.assertEqual(result["state"], state, result)
        self.assertFalse(result["publisher_attested"])
        self.assertFalse(result["defender_verified_clean"])
        self.assertFalse(result["document_release_authorized"])
        self.assertEqual(result["document_state"], "PENDING_SCAN")
        return result

    def test_001_matching_log_is_explicitly_unattested(self):
        self.assertTrue(self.check("CORROBORATED_UNATTESTED")["log_correlated"])

    def test_002_t132_missing_hold(self):
        self.check("HOLD_T132", t132={})

    def test_003_t132_claims_attested_hold(self):
        self.check("HOLD_T132", t132=dict(self.t132, publisher_attested=True))

    def test_004_t132_claims_release_hold(self):
        self.check("HOLD_T132", t132=dict(self.t132, document_release_authorized=True))

    def test_005_t132_not_pending_hold(self):
        self.check("HOLD_T132", t132=dict(self.t132, document_state="RELEASED"))

    def test_006_no_log_hold(self):
        self.check("HOLD_LOG_MISSING", rows=[])

    def test_007_duplicate_log_hold(self):
        self.check("HOLD_LOG_AMBIGUOUS", rows=[self.log, self.log])

    def test_008_unbounded_rows_hold(self):
        self.check("HOLD_LOG_RESPONSE", rows=[self.log] * 9)

    def test_009_wrong_type_hold(self):
        row=dict(self.log,Type="Other"); self.check("HOLD_LOG_SCHEMA",row=row)

    def test_010_missing_column_hold(self):
        row=dict(self.log);del row["TenantId"];self.check("HOLD_LOG_SCHEMA", row=row)

    def test_011_nonclean_results_hold(self):
        for value in ("Malicious", "Error", "Not Scanned", "No threats found", "UNKNOWN"):
            with self.subTest(result=value):
                self.check("HOLD_LOG_NOT_CLEAN", row=dict(self.log, ScanResultType=value))

    def test_012_storage_and_uri_mismatch(self):
        for key,value in (("StorageAccountName","otheracct"),
                          ("ScannedObjectUri",self.binding.blob_uri+"?sig=abc"),
                          ("ScannedObjectUri","https://evil.example/blob")):
            with self.subTest(key=key,value=value):
                self.check("HOLD_LOG_BINDING", row=dict(self.log,**{key:value}))

    def test_013_etag_case_and_quote_normalized(self):
        self.check("CORROBORATED_UNATTESTED", row=dict(self.log, ScannedObjectEtag='"0xABCDEF0123456789"'))

    def test_014_changed_etag_hold(self):
        self.check("HOLD_LOG_BINDING",row=dict(self.log, ScannedObjectEtag="0x1234567890abcdef"))

    def test_015_invalid_etag_hold(self):
        self.check("HOLD_LOG_SCHEMA",row=dict(self.log, ScannedObjectEtag="SAS"))

    def test_016_wrong_correlation_hold(self):
        self.check("HOLD_LOG_BINDING",row=dict(self.log, CorrelationId="other"))

    def test_017_wrong_log_resource_hold(self):
        self.check("HOLD_LOG_ORIGIN",row=dict(self.log, _ResourceId="/subscriptions/other"))

    def test_018_wrong_workspace_hold(self):
        self.check("HOLD_LOG_ORIGIN",row=dict(self.log, TenantId=SUB))

    def test_019_wrong_subscription_hold(self):
        self.check("HOLD_LOG_ORIGIN",row=dict(self.log, _SubscriptionId=WS))

    def test_020_changed_scan_time_hold(self):
        self.check("HOLD_LOG_TIME",row=dict(self.log, ScanFinishedTimeUtc="2026-11-27T00:50:00Z"))

    def test_021_stale_scan_hold(self):
        self.check("HOLD_LOG_TIME",now=NOW+172800)

    def test_022_future_scan_hold(self):
        self.check("HOLD_LOG_TIME",now=NOW-3600)

    def test_023_pre_scan_generated_time_hold(self):
        self.check("HOLD_LOG_TIME",row=dict(self.log, TimeGenerated="2026-11-26T22:00:00Z"))

    def test_024_bad_time_hold(self):
        self.check("HOLD_LOG_TIME",row=dict(self.log,TimeGenerated="yesterday"))

    def test_025_invalid_policy_hash_rejected(self):
        with self.assertRaises(ValueError):
            dataclasses.replace(self.binding, content_sha256="bad")

    def test_026_no_log_proves_authenticity(self):
        self.assertEqual(self.check("CORROBORATED_UNATTESTED")["evidence_scope"],"OFFLINE_UNTRUSTED_FIXTURE")


class IamContractTests(unittest.TestCase):
    def setUp(self):
        self.kw = dict(queue_scope=QUEUE,topic_scope=TOPIC,writer_scope=ACCOUNT,
                       allowed_worker="worker1", allowed_delivery="eventgrid1",
                       allowed_publisher="defender1",allowed_scanner="scanner1")
        self.grants = [
            {"principal_id":"worker1","scope":QUEUE,"role":"Azure Service Bus Data Receiver"},
            {"principal_id":"eventgrid1","scope":QUEUE,"role":"Azure Service Bus Data Sender"},
            {"principal_id":"defender1","scope":TOPIC,"role":"EventGrid Data Sender"},
            {"principal_id":"scanner1","scope":ACCOUNT,"role":"Storage Blob Data Owner"},
        ]

    def check(self, expected, grants):
        result = audit_iam_snapshot(grants, **self.kw)
        self.assertEqual(result["state"],expected)
        self.assertFalse(result["publisher_attested"])
        self.assertFalse(result["document_release_authorized"])

    def test_027_minimum_static_contract_unattested(self):
        self.check("STATIC_IAM_CONSISTENT_UNATTESTED",list(self.grants))

    def test_028_missing_receiver_hold(self):
        self.check("HOLD_IAM_MISSING",list(self.grants[1:]))

    def test_029_unknown_tag_writer_hold(self):
        self.check("HOLD_IAM_EXCESS", self.grants+[dict(self.grants[-1],principal_id="rogue")])

    def test_030_subscription_level_broad_role_hold(self):
        self.check("HOLD_IAM_EXCESS", [dict(self.grants[0],scope=f"/subscriptions/{SUB}")]+self.grants[1:])

    def test_031_duplicate_assignment_hold(self):
        self.check("HOLD_IAM_EXCESS",self.grants+[self.grants[0]])

    def test_032_custom_role_hold(self):
        self.check("HOLD_IAM_EXCESS",self.grants+[dict(self.grants[0],role="Custom Blob Tags Writer")])

    def test_033_malformed_assignment_hold(self):
        self.check("HOLD_IAM_SNAPSHOT",[{"role":"bad"}])

    def test_034_unbounded_snapshot_hold(self):
        self.check("HOLD_IAM_SNAPSHOT",self.grants*33)

    def test_035_no_snapshot_hold(self):
        self.check("HOLD_IAM_SNAPSHOT",None)

    def test_036_empty_snapshot_hold(self):
        self.check("HOLD_IAM_MISSING",[])


if __name__ == "__main__":
    unittest.main()
