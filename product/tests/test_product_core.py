"""Offline T115 tests: synthetic actors and a local SQLite store ONLY."""
import hashlib
import json
import tempfile
import time
import unittest
from pathlib import Path

from boai import auth, core


class ProductCoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.db=core.connect(Path(self.tmp.name)/"db.sqlite3")
        core.initialize(self.db)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def make(self, content="alpha synthetic text",actor="ACT-02",filename="test.txt"):
        return core.upload(self.db,actor,filename,content)

    def test_01_actor_matrix_has_42_and_14_departments(self):
        rows=self.db.execute("SELECT * FROM actors ORDER BY id").fetchall()
        self.assertEqual(len(rows),42)
        self.assertEqual(len({x["department"] for x in rows}),14)
        for n in range(14):
            self.assertEqual({x["role"] for x in rows if x["department"]==n+1},set(core.ROLES))

    def test_02_viewer_cannot_upload(self):
        with self.assertRaises(core.AppError) as ex:self.make(actor="ACT-01")
        self.assertEqual(ex.exception.status,403)
        self.assertEqual(self.db.execute("SELECT count(*) FROM documents").fetchone()[0],0)

    def test_03_registrar_uploads_atomic_document_and_job(self):
        doc=self.make()
        self.assertEqual(doc["status"],"PENDING_DEV_SCAN")
        self.assertEqual(self.db.execute("SELECT count(*) FROM jobs").fetchone()[0],1)
        self.assertEqual(self.db.execute("SELECT count(*) FROM audit").fetchone()[0],1)

    def test_04_cross_department_direct_idor_404(self):
        doc=self.make()
        with self.assertRaises(core.AppError) as ex:core.get_document(self.db,"ACT-05",doc["id"])
        self.assertEqual(ex.exception.status,404)
        self.assertNotIn(doc["id"],[d["id"] for d in core.list_documents(self.db,"ACT-05")])

    def test_05_same_department_viewer_requires_document_acl(self):
        doc=self.make()
        with self.assertRaises(core.AppError):core.get_document(self.db,"ACT-01",doc["id"])
        core.set_document_acl(self.db,"ACT-03",doc["id"],"ACT-01",True)
        self.assertEqual(core.get_document(self.db,"ACT-01",doc["id"])["id"],doc["id"])

    def test_06_duplicate_document_blocked_same_department(self):
        self.make()
        with self.assertRaises(core.AppError) as ex:self.make(filename="other.txt")
        self.assertEqual(ex.exception.status,409)

    def test_07_duplicate_content_allowed_different_department(self):
        self.make()
        self.make(actor="ACT-05")
        self.assertEqual(self.db.execute("SELECT count(*) FROM documents").fetchone()[0],2)

    def test_08_upload_filename_traversal_and_invalid_extension_rejected(self):
        for name in ("../a.txt","sub/a.txt","secret.zip","bad\\x.txt","a\n.txt"):
            with self.subTest(name=name),self.assertRaises(core.AppError):self.make(filename=name)

    def test_09_oversize_document_rejected(self):
        with self.assertRaises(core.AppError) as ex:self.make(content="X"*(core.MAX_UPLOAD+1))
        self.assertEqual(ex.exception.status,413)

    def test_10_worker_extractively_summarizes_but_not_AI(self):
        d=self.make(content="a  b\nsynthetic document")
        self.assertEqual(core.process_once(self.db),"EXTRACTIVE_PREVIEW_READY")
        view=core.get_document(self.db,"ACT-02",d["id"])
        self.assertEqual(view["preview256"],"a b synthetic document")
        self.assertEqual(view["summary_quality"],"EXTRACTIVE_PREVIEW_NOT_AI")
        self.assertEqual(view["malware_scan"],"SYNTHETIC_NOT_DEFENDER")

    def test_11_dev_synthetic_malware_marker_is_quarantined(self):
        d=self.make(content="EICAR-STANDARD-ANTIVIRUS-TEST-FILE local test marker")
        self.assertEqual(core.process_once(self.db),"DEV_TEST_QUARANTINED")
        self.assertIsNone(core.get_document(self.db,"ACT-02",d["id"])["preview256"])

    def test_12_stale_claim_cannot_resurrect_deleted_document(self):
        d=self.make()
        claim=core.claim_job(self.db)
        core.delete_document(self.db,"ACT-03",d["id"])
        self.assertEqual(core.settle_job(self.db,claim),"STALE_SOURCE_NO_WRITE")
        with self.assertRaises(core.AppError):core.get_document(self.db,"ACT-01",d["id"])
        self.assertEqual(self.db.execute("SELECT count(*) FROM documents WHERE status='DELETED'").fetchone()[0],1)

    def test_13_stale_lease_cannot_commit(self):
        d=self.make()
        c1=core.claim_job(self.db,now=1000,lease_seconds=2)
        c2=core.claim_job(self.db,now=1003,lease_seconds=30)
        self.assertNotEqual(c1["lease_token"],c2["lease_token"])
        self.assertEqual(core.settle_job(self.db,c1,now=1004),"STALE_LEASE_REJECTED")
        self.assertEqual(core.settle_job(self.db,c2,now=1004),"EXTRACTIVE_PREVIEW_READY")

    def test_14_idempotent_worker_after_commit(self):
        self.make()
        self.assertEqual(core.process_once(self.db),"EXTRACTIVE_PREVIEW_READY")
        self.assertEqual(core.process_once(self.db),"IDLE")
        self.assertEqual(self.db.execute("SELECT count(*) FROM audit WHERE action='WORKER'").fetchone()[0],1)

    def test_15_three_failures_move_job_dlq(self):
        self.make()
        for expected in ("QUEUED","QUEUED","DLQ"):
            self.assertEqual(core.process_once(self.db,inject_failure=True),expected)
        self.assertEqual(core.process_once(self.db),"IDLE")
        self.assertEqual(self.db.execute("SELECT status FROM jobs").fetchone()[0],"DLQ")

    def test_16_viewer_cannot_delete_or_read_audit(self):
        d=self.make()
        for operation in (lambda:core.delete_document(self.db,"ACT-01",d["id"]),
                          lambda:core.audit_events(self.db,"ACT-01")):
            with self.assertRaises(core.AppError) as ex:operation()
            self.assertEqual(ex.exception.status,403)

    def test_17_department_manager_can_delete_and_inspect_own_audit(self):
        d=self.make()
        result=core.delete_document(self.db,"ACT-03",d["id"])
        self.assertTrue(result["deleted"])
        self.assertTrue(any(x["action"]=="DELETE" for x in core.audit_events(self.db,"ACT-03")))
        self.assertFalse(any(x["doc_id"]==d["id"] for x in core.audit_events(self.db,"ACT-06")))

    def test_18_search_isolation_and_literal_wildcards(self):
        d=self.make(content="team secret text")
        self.make(actor="ACT-05",content="foreign team secret text")
        core.process_once(self.db);core.process_once(self.db)
        core.set_document_acl(self.db,"ACT-03",d["id"],"ACT-01",True)
        ids=[x["id"] for x in core.list_documents(self.db,"ACT-01","secret")]
        self.assertEqual(ids,[d["id"]])
        self.assertEqual(core.list_documents(self.db,"ACT-01","%"),[])

    def test_19_deleted_content_is_purged_from_local_store(self):
        d=self.make(content="sensitive synthetic fixture")
        core.delete_document(self.db,"ACT-03",d["id"])
        row=self.db.execute("SELECT content,preview256 FROM documents WHERE id=?",(d["id"],)).fetchone()
        self.assertEqual(row["content"],b"")
        self.assertIsNone(row["preview256"])

    def test_20_strict_json_rejects_duplicate_keys_and_nan(self):
        for bad in (b'{"x":1,"x":2}',b'{"x":NaN}',b'[1,2]'):
            with self.assertRaises(ValueError):core.strict_json(bad)

    def test_21_local_hmac_token_and_mutation(self):
        key="z"*48
        token=auth.mint("ACT-02",key,now=100)
        self.assertEqual(auth.verify(token,key,now=150),"ACT-02")
        with self.assertRaises(core.AppError):auth.verify(token,key,now=2000)
        with self.assertRaises(core.AppError):auth.verify(token[:-2]+"bb",key,now=150)

    def test_22_readiness_fails_closed_for_azure(self):
        r=core.readiness()
        self.assertEqual(r["release"],"NO_GO")
        self.assertEqual(r["real_entra"],"NOT_IMPLEMENTED")
        self.assertEqual(r["ai_summaries"],"NOT_IMPLEMENTED")

    def test_23_fake_role_in_actor_id_cannot_escalate(self):
        with self.assertRaises(core.AppError):core.upload(self.db,"ACT-01:DEPARTMENT_MANAGER","x.txt","x")

    def test_24_worker_reference_after_replay_never_double_writes(self):
        self.make()
        claim=core.claim_job(self.db)
        self.assertEqual(core.settle_job(self.db,claim),"EXTRACTIVE_PREVIEW_READY")
        self.assertEqual(core.settle_job(self.db,claim),"STALE_LEASE_REJECTED")
        self.assertEqual(self.db.execute("SELECT count(*) FROM audit WHERE action='WORKER'").fetchone()[0],1)

    def test_25_document_acl_revocation_blocks_direct_read_and_search(self):
        d=self.make()
        core.set_document_acl(self.db,"ACT-03",d["id"],"ACT-01",True)
        self.assertEqual(len(core.list_documents(self.db,"ACT-01")),1)
        core.set_document_acl(self.db,"ACT-03",d["id"],"ACT-01",False)
        self.assertEqual(core.list_documents(self.db,"ACT-01"),[])
        with self.assertRaises(core.AppError) as e:core.get_document(self.db,"ACT-01",d["id"])
        self.assertEqual(e.exception.status,404)

    def test_26_acl_grant_never_crosses_department(self):
        d=self.make()
        with self.assertRaises(core.AppError) as e:core.set_document_acl(self.db,"ACT-03",d["id"],"ACT-04",True)
        self.assertEqual(e.exception.status,404)

    def test_27_registrar_cannot_modify_acl(self):
        d=self.make()
        with self.assertRaises(core.AppError) as e:core.set_document_acl(self.db,"ACT-02",d["id"],"ACT-01",True)
        self.assertEqual(e.exception.status,403)

    def test_28_owner_read_acl_cannot_be_revoked(self):
        d=self.make()
        with self.assertRaises(core.AppError) as e:core.set_document_acl(self.db,"ACT-03",d["id"],"ACT-02",False)
        self.assertEqual(e.exception.status,409)

    def test_29_all_14_department_viewers_cannot_register(self):
        for n in range(14):
            with self.subTest(department=n+1), self.assertRaises(core.AppError) as e:
                self.make(actor=f"ACT-{n*3+1:02d}",content=f"fixture-{n}")
            self.assertEqual(e.exception.status,403)

    def test_30_all_14_department_managers_can_register(self):
        for n in range(14):
            doc=self.make(actor=f"ACT-{n*3+3:02d}",content=f"test from dept {n}")
            self.assertEqual(core.get_document(self.db,f"ACT-{n*3+3:02d}",doc["id"])["department"],n+1)

    def test_31_all_42_actors_excluded_outside_owner_department(self):
        doc=self.make()
        for n in range(4,43):
            actor=f"ACT-{n:02d}"
            with self.subTest(actor=actor),self.assertRaises(core.AppError) as e:
                core.get_document(self.db,actor,doc["id"])
            self.assertEqual(e.exception.status,404)

    def test_32_acl_revocation_rejects_false_boolean_spoof(self):
        doc=self.make()
        with self.assertRaises(core.AppError) as e:
            core.set_document_acl(self.db,"ACT-03",doc["id"],"ACT-01","true")
        self.assertEqual(e.exception.status,400)

    def test_33_expired_or_invalid_actor_is_rejected(self):
        self.db.execute("UPDATE actors SET active=0 WHERE id='ACT-02'")
        with self.assertRaises(core.AppError) as e:self.make()
        self.assertEqual(e.exception.status,401)

    def test_34_multibyte_byte_ceiling_is_enforced(self):
        with self.assertRaises(core.AppError) as e:self.make(content="😀"*20000)
        self.assertEqual(e.exception.status,413)

    def test_35_a_stale_worker_cannot_fail_new_lease(self):
        self.make()
        old=core.claim_job(self.db,now=100,lease_seconds=1)
        new=core.claim_job(self.db,now=102,lease_seconds=10)
        self.assertEqual(core.fail_job(self.db,old),"STALE_LEASE_REJECTED")
        self.assertEqual(core.settle_job(self.db,new,now=103),"EXTRACTIVE_PREVIEW_READY")

    def test_36_foreign_manager_cannot_delete_document(self):
        doc=self.make()
        with self.assertRaises(core.AppError) as e:core.delete_document(self.db,"ACT-06",doc["id"])
        self.assertEqual(e.exception.status,404)
        self.assertEqual(core.get_document(self.db,"ACT-02",doc["id"])["status"],"PENDING_DEV_SCAN")

if __name__=="__main__":unittest.main()
