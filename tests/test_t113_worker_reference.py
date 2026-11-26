"""Deterministic synthetic worker invariants, deliberately NOT actual SUT tests."""
import unittest
from assurance.t113_worker_reference import SyntheticWorker, InvariantViolation, InjectedCrash, assessment


class WorkerReferenceContract(unittest.TestCase):
    def setUp(self):
        self.w = SyntheticWorker(max_deliveries=3)
        self.d = self.w.create('DOC-SYNTHETIC-1','D01','version-1','etag-1','sha-digest-1')
        self.epoch = self.w.acquire_epoch(self.d.document_id)
        self.scan_args = dict(event_id='event-1',publisher=self.w.MOCK_APPROVED_PUBLISHER,
                              version='version-1',etag='etag-1',digest='sha-digest-1',verdict='CLEAN')

    def scan_clean(self):
        return self.w.record_scan(self.d.document_id,**self.scan_args)

    def commit(self, msg='msg-1', **kwargs):
        return self.w.process(self.d.document_id,message_id=msg,
                              epoch=kwargs.get('epoch',self.epoch),
                              expected_revision=kwargs.get('revision',self.d.revision),
                              fail_at=kwargs.get('fail_at'))

    def test_01_unscanned_document_never_publishes(self):
        with self.assertRaisesRegex(InvariantViolation,'SCAN_NOT_VERIFIED'):
            self.commit()
        self.assertFalse(self.d.searchable)

    def test_02_clean_scan_allows_single_outbox_commit_and_dispatch(self):
        self.scan_clean()
        self.assertEqual(self.commit(),'COMMIT_WITH_OUTBOX')
        self.assertEqual(self.w.dispatch(self.d.document_id),'DELIVERED_TO_SYNTHETIC_IDEMPOTENT_SINK')
        self.assertTrue(self.d.searchable)
        self.assertEqual(len(self.d.outbox),1)

    def test_03_untrusted_scan_publisher_rejected(self):
        x=dict(self.scan_args,publisher='FORGED')
        with self.assertRaisesRegex(InvariantViolation,'UNTRUSTED_PUBLISHER'):
            self.w.record_scan(self.d.document_id,**x)
        self.assertEqual(self.d.scan_state,'PENDING')

    def test_04_old_etag_rejected(self):
        with self.assertRaisesRegex(InvariantViolation,'SOURCE_GENERATION_MISMATCH'):
            self.w.record_scan(self.d.document_id,**dict(self.scan_args,etag='old'))

    def test_05_old_blob_version_rejected(self):
        with self.assertRaisesRegex(InvariantViolation,'SOURCE_GENERATION_MISMATCH'):
            self.w.record_scan(self.d.document_id,**dict(self.scan_args,version='old'))

    def test_06_wrong_blob_sha_rejected(self):
        with self.assertRaisesRegex(InvariantViolation,'SOURCE_GENERATION_MISMATCH'):
            self.w.record_scan(self.d.document_id,**dict(self.scan_args,digest='mismatch'))

    def test_07_malicious_scan_refuses_processing(self):
        self.w.record_scan(self.d.document_id,**dict(self.scan_args,verdict='MALICIOUS'))
        with self.assertRaisesRegex(InvariantViolation,'SCAN_NOT_VERIFIED'):
            self.commit()
        self.assertFalse(self.d.searchable)

    def test_08_unsupported_scan_verdict_rejected(self):
        with self.assertRaisesRegex(InvariantViolation,'UNRECOGNIZED'):
            self.w.record_scan(self.d.document_id,**dict(self.scan_args,verdict='UNKNOWN'))

    def test_09_stale_worker_epoch_rejected(self):
        self.scan_clean(); old=self.epoch
        self.epoch=self.w.acquire_epoch(self.d.document_id)
        with self.assertRaisesRegex(InvariantViolation,'STALE_WORKER'):
            self.commit(epoch=old)

    def test_10_wrong_cas_version_rejected(self):
        self.scan_clean()
        with self.assertRaisesRegex(InvariantViolation,'CAS_REVISION'):
            self.commit(revision=999)
        self.assertEqual(len(self.d.outbox),0)

    def test_11_crash_before_commit_has_no_side_effects(self):
        self.scan_clean()
        with self.assertRaisesRegex(InjectedCrash,'BEFORE_ATOMIC_COMMIT'):
            self.commit(fail_at='before_atomic_commit')
        self.assertEqual(self.d.revision,0)
        self.assertEqual(len(self.d.outbox),0)
        self.assertEqual(self.commit(),'COMMIT_WITH_OUTBOX')

    def test_12_crash_after_commit_before_ack_retries_idempotently(self):
        self.scan_clean()
        with self.assertRaisesRegex(InjectedCrash,'MESSAGE_NOT_SETTLED'):
            self.commit(fail_at='after_commit_before_ack')
        self.assertEqual(self.commit(revision=0),'DUPLICATE_MESSAGE_NO_SIDE_EFFECT')
        self.assertEqual(self.d.revision,1)
        self.assertEqual(len(self.d.outbox),1)

    def test_13_two_message_ids_same_generation_single_outbox(self):
        self.scan_clean();self.commit('first');self.commit('second')
        self.assertEqual(len(self.d.outbox),1)
        self.assertEqual(self.d.revision,2)

    def test_14_duplicate_scan_id_is_idempotent(self):
        self.scan_clean()
        self.assertEqual(self.scan_clean(),'DUPLICATE_SCAN_IGNORED')

    def test_15_same_scan_id_with_different_verdict_blocks(self):
        self.scan_clean();self.commit();self.w.dispatch(self.d.document_id)
        with self.assertRaisesRegex(InvariantViolation,'SCAN_EVENT_ID_REUSED'):
            self.w.record_scan(self.d.document_id,**dict(self.scan_args,verdict='MALICIOUS'))
        self.assertEqual(self.d.scan_state,'BLOCKED_CONFLICT')
        self.assertFalse(self.d.searchable)

    def test_16_late_conflicting_scan_quarantines(self):
        self.scan_clean()
        self.assertEqual(self.w.record_scan(self.d.document_id,**dict(self.scan_args,event_id='different',verdict='MALICIOUS')),'CONFLICT_QUARANTINED')
        self.assertFalse(self.d.searchable)

    def test_17_changed_blob_requires_new_scan_and_epoch(self):
        self.scan_clean();self.commit();self.w.dispatch(self.d.document_id)
        self.assertTrue(self.d.searchable)
        self.w.update_document(self.d.document_id,version='version-2',etag='etag-2',digest='sha-digest-2')
        self.assertFalse(self.d.searchable)
        with self.assertRaisesRegex(InvariantViolation,'STALE_WORKER'):
            self.commit()
        with self.assertRaisesRegex(InvariantViolation,'SOURCE_GENERATION_MISMATCH'):
            self.w.record_scan(self.d.document_id,**self.scan_args)

    def test_18_delete_tombstone_prevents_resurrection(self):
        self.scan_clean();self.commit();self.w.dispatch(self.d.document_id)
        self.w.delete(self.d.document_id)
        self.assertFalse(self.d.searchable)
        with self.assertRaisesRegex(InvariantViolation,'DELETED'):
            self.w.record_scan(self.d.document_id,**dict(self.scan_args,event_id='late'))
        with self.assertRaisesRegex(InvariantViolation,'DELETED'):
            self.commit()

    def test_19_duplicate_dispatch_requires_idempotent_sink(self):
        self.scan_clean();self.commit()
        self.w.dispatch(self.d.document_id)
        self.assertEqual(self.w.dispatch(self.d.document_id),'IDEMPOTENT_DISPATCH')
        self.assertEqual(len(self.d.delivered),1)

    def test_20_max_failure_count_enters_DLQ(self):
        for _ in range(2):self.assertEqual(self.w.fail_delivery(self.d.document_id,'poison'),'RETRYABLE_FAILURE')
        self.assertEqual(self.w.fail_delivery(self.d.document_id,'poison'),'DEAD_LETTERED')
        self.assertEqual(self.w.fail_delivery(self.d.document_id,'poison'),'ALREADY_IN_DLQ')

    def test_21_dlq_replay_needs_approval(self):
        self.scan_clean()
        for _ in range(3):self.w.fail_delivery(self.d.document_id,'poison')
        with self.assertRaisesRegex(InvariantViolation,'REPLAY_NOT_APPROVED'):
            self.w.replay_dead_letter(self.d.document_id,'poison',approved=False,epoch=self.epoch)
        self.assertIn('poison',self.d.dead_letter_ids)

    def test_22_dlq_replay_needs_fresh_fenced_epoch(self):
        self.scan_clean()
        for _ in range(3):self.w.fail_delivery(self.d.document_id,'poison')
        old=self.epoch;self.epoch=self.w.acquire_epoch(self.d.document_id)
        with self.assertRaisesRegex(InvariantViolation,'STALE_WORKER'):
            self.w.replay_dead_letter(self.d.document_id,'poison',approved=True,epoch=old)
        self.assertEqual(self.w.replay_dead_letter(self.d.document_id,'poison',approved=True,epoch=self.epoch),
                         'REQUEUED_FOR_REVIEWED_REPROCESSING')
        self.assertNotIn('poison',self.d.dead_letter_ids)

    def test_23_dlq_replay_dirty_source_denied(self):
        for _ in range(3):self.w.fail_delivery(self.d.document_id,'poison')
        with self.assertRaisesRegex(InvariantViolation,'UNSAFE_DLQ_REPLAY'):
            self.w.replay_dead_letter(self.d.document_id,'poison',approved=True,epoch=self.epoch)

    def test_24_offline_assessment_never_claims_product_green(self):
        result=assessment()
        self.assertTrue(result['synthetic_reference'])
        self.assertEqual(result['real_sut_execution'],'NOT_EXECUTED')
        self.assertEqual(result['release_gate'],'NO_GO')

if __name__ == '__main__':
    unittest.main()
