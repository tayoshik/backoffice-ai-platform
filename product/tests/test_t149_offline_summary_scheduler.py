"""T149 local-only rate/budget/retry controls, synthetic fixture only.

No cloud calls, model calls, actual billing, document release or IAM claims.
"""
import hashlib
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from dataclasses import replace
from unittest.mock import Mock

from boai.summary_variants import MARKER, catalog, Variant
from boai.offline_summary_scheduler import (
    DryRunLimits, OfflineSummaryScheduler, SimulatedCrash,
)

RAW = MARKER + (b'Budget change is synthetic evidence only. No approved release.\n' * 4)
SHA = hashlib.sha256(RAW).hexdigest()
VARIANTS = catalog()
V = Variant(1, 'YEAR_1', 256)


def actor_for(variant):
    return f'ACT-{(variant.department_index - 1)*3 + 2:02d}'


def secure(case, result):
    case.assertEqual(result['release'], 'NO_GO')
    case.assertEqual(result['formal_st'], '0/20')
    case.assertEqual(result['document_state'], 'PENDING_SCAN')
    for key in ('model_invoked', 'actual_cloud_cost_measured', 'actual_tokens_billed',
                'authorization_granted', 'summarization_authorized',
                'document_release_authorized', 'search_index_authorized',
                'defender_verified_clean', 'business_policy_approved',
                'azure_environment_verified', 'real_document_input_processed'):
        case.assertIs(result[key], False, key)
    case.assertNotIn('candidate_text', result)
    case.assertNotIn('prompt', result)


class SchedulerTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'scheduler.sqlite3'
        self.limits=DryRunLimits()
        self.engine=OfflineSummaryScheduler(self.path,self.limits)

    def fresh(self, **kwargs):
        self.limits=DryRunLimits(**kwargs)
        self.path=Path(self.tmp.name)/('custom'+str(len(list(Path(self.tmp.name).iterdir())))+'.sqlite3')
        self.engine=OfflineSummaryScheduler(self.path,self.limits)

    def sub(self, ident='req-1000', variant=V, now=1000, raw=RAW, sha=SHA,
            actor=None, **kwargs):
        r=self.engine.submit(ident,actor or (actor_for(variant) if isinstance(variant,Variant) else 'ACT-02'),variant,raw,
                             pinned_sha256=sha,now=now,**kwargs)
        secure(self,r)
        return r

    def lease(self, now=1001, **kwargs):
        r,t=self.engine.claim(now=now,**kwargs)
        secure(self,r)
        return r,t

    def test_001_submit_queued_only(self):
        r=self.sub();self.assertEqual(r['state'],'SIMULATED_QUEUED_UNATTESTED_HOLD')
    def test_002_no_llm_invocation(self):
        self.sub();r,t=self.lease();self.assertFalse(r['model_invoked']);self.assertIsNotNone(t)
    def test_003_repeat_request_no_new_job(self):
        self.sub();r=self.sub();self.assertTrue(r['idempotent_replay'])
        self.assertEqual(self.engine.verify()['synthetic_jobs'],1)
    def test_004_conflicting_request_payload(self):
        self.sub();self.assertEqual(self.sub(variant=Variant(1,'YEAR_10',256))['state'],'HOLD_IDEMPOTENCY_CONFLICT')
    def test_005_different_source_hash_conflict(self):
        self.sub();raw=RAW+b'new source';sha=hashlib.sha256(raw).hexdigest()
        self.assertEqual(self.sub(raw=raw,sha=sha)['state'],'HOLD_IDEMPOTENCY_CONFLICT')
    def test_006_bad_hash(self):
        self.assertEqual(self.sub(sha='0'*64)['state'],'HOLD_T148_QUALITY')
    def test_007_real_document_rejected(self):
        self.assertEqual(self.sub(raw=b'private customer data',sha=hashlib.sha256(b'private customer data').hexdigest())['state'],'HOLD_T148_QUALITY')
    def test_008_canary_rejected(self):
        raw=RAW+b'\nT148_SENSITIVE_CANARY_ABCDEF12'
        self.assertEqual(self.sub(raw=raw,sha=hashlib.sha256(raw).hexdigest())['state'],'HOLD_T148_QUALITY')
    def test_009_invalid_actor(self):
        self.assertEqual(self.sub(actor='ACT-99')['state'],'HOLD_SCOPE_OR_IDENTITY')
    def test_010_wrong_department_actor(self):
        self.assertEqual(self.sub(actor='ACT-05')['state'],'HOLD_SCOPE_OR_IDENTITY')
    def test_011_claimed_authority_rejected(self):
        self.assertEqual(self.sub(asserted_authority={'approved': True})['state'],'HOLD_SCOPE_OR_IDENTITY')
    def test_012_unknown_classification(self):
        self.assertEqual(self.sub(classification='APPROVED')['state'],'HOLD_SCOPE_OR_IDENTITY')
    def test_013_restricted_classification_rejected(self):
        self.assertEqual(self.sub(classification='T141_DRAFT_RESTRICTED')['state'],'HOLD_SCOPE_OR_IDENTITY')
    def test_014_bad_variant(self):
        self.assertEqual(self.sub(variant='YEAR_1')['state'],'HOLD_SCOPE_OR_IDENTITY')
    def test_015_unsafe_request_id(self):
        self.assertEqual(self.sub(ident='../../private')['state'],'HOLD_SCOPE_OR_IDENTITY')
    def test_016_request_id_too_short(self):
        self.assertEqual(self.sub(ident='r')['state'],'HOLD_SCOPE_OR_IDENTITY')
    def test_017_invalid_clock(self):
        self.assertEqual(self.sub(now=True)['state'],'HOLD_CLOCK_ROLLBACK')
    def test_018_clock_reversal_on_submit(self):
        self.sub(now=1000);self.assertEqual(self.sub('req-2000',now=999)['state'],'HOLD_CLOCK_ROLLBACK')
    def test_019_clock_reversal_on_claim(self):
        self.sub(now=1000);self.assertEqual(self.lease(now=999)[0]['state'],'HOLD_CLOCK_ROLLBACK')
    def test_020_lease_granted(self):
        self.sub();r,t=self.lease();self.assertEqual(r['state'],'SIMULATED_LEASED_UNATTESTED_HOLD')
        self.assertIsInstance(t['lease_token'],str)
    def test_021_finish_simulation_only(self):
        self.sub();_,ticket=self.lease();r=self.engine.finish(ticket,now=1002)
        secure(self,r);self.assertEqual(r['state'],'SIMULATED_DONE_UNATTESTED_HOLD')
    def test_022_double_finish_rejected(self):
        self.sub();_,ticket=self.lease();self.engine.finish(ticket,now=1002)
        r=self.engine.finish(ticket,now=1003);secure(self,r)
        self.assertEqual(r['state'],'HOLD_STALE_OR_FORGED_LEASE')
    def test_023_no_requeue_after_finish(self):
        self.sub();_,ticket=self.lease();self.engine.finish(ticket,now=1002)
        self.assertEqual(self.lease(now=1003)[0]['state'],'SIMULATED_IDLE_UNATTESTED_HOLD')
    def test_024_expired_lease_fails(self):
        self.sub();_,ticket=self.lease()
        r=self.engine.finish(ticket,now=ticket['lease_until']);secure(self,r)
        self.assertEqual(r['state'],'HOLD_STALE_OR_FORGED_LEASE')
    def test_025_old_lease_fenced_after_new(self):
        self.sub();_,old=self.lease()
        _,new=self.lease(now=old['lease_until'])
        self.assertNotEqual(old['lease_token'],new['lease_token'])
        r=self.engine.finish(old,now=new['lease_until']-1);secure(self,r)
        self.assertEqual(r['state'],'HOLD_STALE_OR_FORGED_LEASE')
    def test_026_new_lease_can_finish(self):
        self.sub();_,old=self.lease();_,new=self.lease(now=old['lease_until'])
        self.assertEqual(self.engine.finish(new,now=new['lease_until']-1)['state'],'SIMULATED_DONE_UNATTESTED_HOLD')
    def test_027_forged_token_rejected(self):
        self.sub();_,ticket=self.lease();ticket['lease_token']='f'*48
        self.assertEqual(self.engine.finish(ticket,now=1002)['state'],'HOLD_STALE_OR_FORGED_LEASE')
    def test_028_ticket_schema_extra_field(self):
        self.sub();_,ticket=self.lease();ticket['authorized']=True
        self.assertEqual(self.engine.finish(ticket,now=1002)['state'],'HOLD_LEASE_TICKET')
    def test_029_unknown_ticket(self):
        self.sub();_,ticket=self.lease();ticket['request_id']='nonexistent'
        self.assertEqual(self.engine.finish(ticket,now=1002)['state'],'HOLD_UNKNOWN_JOB')
    def test_030_forged_authority_finish(self):
        self.sub();_,ticket=self.lease()
        self.assertEqual(self.engine.finish(ticket,now=1002,claimed_authority=True)['state'],'HOLD_FORGED_AUTHORITY')
    def test_031_failure_schedules_retry(self):
        self.sub();_,ticket=self.lease();r=self.engine.fail(ticket,now=1002);secure(self,r)
        self.assertEqual(r['state'],'SIMULATED_RETRY_HOLD')
    def test_032_backoff_window_not_yet(self):
        self.sub();_,ticket=self.lease();self.engine.fail(ticket,now=1002)
        self.assertEqual(self.lease(now=1003)[0]['state'],'SIMULATED_IDLE_UNATTESTED_HOLD')
    def test_033_backoff_after_delay(self):
        self.sub();_,ticket=self.lease();self.engine.fail(ticket,now=1002)
        self.assertEqual(self.lease(now=1004)[0]['state'],'SIMULATED_LEASED_UNATTESTED_HOLD')
    def test_034_three_failures_to_dlq(self):
        self.fresh(global_dispatch_per_minute=10,department_dispatch_per_minute=10)
        self.sub()
        for time in (1001,1004,1010):
            _,ticket=self.lease(now=time)
            state=self.engine.fail(ticket,now=time+1)['state']
        self.assertEqual(state,'SIMULATED_DLQ_HOLD')
        self.assertEqual(self.engine.status('req-1000')['simulation_queue_status'],'SIMULATED_DLQ')
    def test_035_dlq_not_automatically_redriven(self):
        self.fresh(global_dispatch_per_minute=10,department_dispatch_per_minute=10)
        self.sub()
        for time in (1001,1004,1010):
            _,ticket=self.lease(now=time);self.engine.fail(ticket,now=time+1)
        self.assertEqual(self.lease(now=1100)[0]['state'],'SIMULATED_IDLE_UNATTESTED_HOLD')
    def test_036_before_commit_crash_rolls_back(self):
        self.sub();
        with self.assertRaises(SimulatedCrash):self.lease(now=1001,fault='before_commit')
        s=self.engine.status('req-1000');self.assertEqual(s['attempts'],0)
        self.assertEqual(self.lease(now=1002)[0]['state'],'SIMULATED_LEASED_UNATTESTED_HOLD')
    def test_037_after_commit_crash_keeps_lease(self):
        self.sub()
        with self.assertRaises(SimulatedCrash):self.lease(now=1001,fault='after_commit')
        s=self.engine.status('req-1000');self.assertEqual(s['simulation_queue_status'],'LEASED')
        self.assertEqual(self.lease(now=1002)[0]['state'],'SIMULATED_IDLE_UNATTESTED_HOLD')
    def test_038_after_commit_crash_recovered_later(self):
        self.sub()
        with self.assertRaises(SimulatedCrash):self.lease(now=1001,fault='after_commit')
        self.assertEqual(self.lease(now=1031)[0]['state'],'SIMULATED_LEASED_UNATTESTED_HOLD')
    def test_039_reopen_same_budget(self):
        self.sub();second=OfflineSummaryScheduler(self.path,self.limits)
        self.assertEqual(second.status('req-1000')['simulation_queue_status'],'QUEUED')
    def test_040_change_quota_on_restart_denied(self):
        self.sub()
        with self.assertRaises(ValueError): OfflineSummaryScheduler(self.path,replace(self.limits,max_attempts=5))
    def test_041_global_queue_backpressure(self):
        self.fresh(global_queue=2,department_queue=2)
        self.sub('req-1000');self.sub('req-2000');
        self.assertEqual(self.sub('req-3000')['state'],'HOLD_BACKPRESSURE')
    def test_042_department_queue_backpressure(self):
        self.fresh(global_queue=5,department_queue=1)
        self.sub('req-1000');self.assertEqual(self.sub('req-2000')['state'],'HOLD_BACKPRESSURE')
    def test_043_other_department_capacity(self):
        self.fresh(global_queue=5,department_queue=1)
        self.sub('req-1000');self.assertEqual(self.sub('req-2000',variant=Variant(2,'YEAR_1',256))['state'],'SIMULATED_QUEUED_UNATTESTED_HOLD')
    def test_044_global_budget(self):
        self.fresh(global_budget_micro=350,department_budget_micro=350)
        first=self.sub('req-1000');self.assertEqual(first['state'],'SIMULATED_QUEUED_UNATTESTED_HOLD')
        self.assertEqual(self.sub('req-2000')['state'],'HOLD_PROJECTED_BUDGET')
    def test_045_department_budget(self):
        self.fresh(global_budget_micro=1000,department_budget_micro=350)
        self.sub('req-1000');self.assertEqual(self.sub('req-2000')['state'],'HOLD_PROJECTED_BUDGET')
    def test_046_budget_other_department(self):
        self.fresh(global_budget_micro=1000,department_budget_micro=350)
        self.sub('req-1000');self.assertEqual(self.sub('req-2000',variant=Variant(2,'YEAR_1',256))['state'],'SIMULATED_QUEUED_UNATTESTED_HOLD')
    def test_047_cancel_releases_queue_capacity(self):
        self.fresh(global_queue=1,department_queue=1)
        self.sub();self.engine.cancel('req-1000',now=1001)
        self.assertEqual(self.sub('req-2000',now=1002)['state'],'SIMULATED_QUEUED_UNATTESTED_HOLD')
    def test_048_cancel_active_lease_denied(self):
        self.sub();self.lease();self.assertEqual(self.engine.cancel('req-1000',now=1002)['state'],'HOLD_ACTIVE_LEASE')
    def test_049_cancel_done_denied(self):
        self.sub();_,t=self.lease();self.engine.finish(t,now=1002)
        self.assertEqual(self.engine.cancel('req-1000',now=1003)['state'],'HOLD_ALREADY_TERMINAL')
    def test_050_unknown_cancel_denied(self):
        self.assertEqual(self.engine.cancel('unknown',now=1000)['state'],'HOLD_UNKNOWN_JOB')
    def test_051_unapproved_status_never_authorizes(self):
        self.sub();secure(self,self.engine.status('req-1000'))
    def test_052_no_real_cost_measured(self):
        self.sub();s=self.engine.verify();secure(self,s)
        self.assertGreater(s['hypothetical_reserved_or_spent_micro'],0)
    def test_053_no_plaintext_in_sqlite(self):
        self.sub()
        db=sqlite3.connect(self.path)
        try:
            for tab in ('work','dispatches','metadata','config'):
                values=db.execute(f'SELECT * FROM {tab}').fetchall()
                self.assertNotIn('Budget change',str(values))
        finally:db.close()
    def test_054_db_file_private(self):
        self.assertEqual(self.path.stat().st_mode & 0o077,0)
    def test_055_symlink_denied(self):
        link=Path(self.tmp.name)/'link.sqlite3';link.symlink_to(self.path)
        with self.assertRaises(ValueError):OfflineSummaryScheduler(link)
    def test_056_world_readable_denied(self):
        os.chmod(self.path,0o644)
        with self.assertRaises(ValueError):OfflineSummaryScheduler(self.path)
    def test_057_not_absolute_path_denied(self):
        with self.assertRaises(ValueError):OfflineSummaryScheduler('relative.sqlite3')
    def test_058_invalid_quota_type(self):
        with self.assertRaises(ValueError):DryRunLimits(global_queue=True)
    def test_059_bad_department_over_global(self):
        with self.assertRaises(ValueError):DryRunLimits(global_queue=1,department_queue=2)
    def test_060_bad_lease_policy(self):
        with self.assertRaises(ValueError):DryRunLimits(lease_seconds=3601)
    def test_061_unknown_fault(self):
        self.sub();self.assertEqual(self.lease(fault='publish')[0]['state'],'HOLD_UNSUPPORTED_FAULT')
    def test_062_fail_expired_token(self):
        self.sub();_,ticket=self.lease()
        self.assertEqual(self.engine.fail(ticket,now=1031)['state'],'HOLD_STALE_OR_FORGED_LEASE')
    def test_063_replay_cost_not_double_count(self):
        self.sub();a=self.engine.verify()['hypothetical_reserved_or_spent_micro']
        self.sub();b=self.engine.verify()['hypothetical_reserved_or_spent_micro'];self.assertEqual(a,b)
    def test_064_same_id_different_department_conflicts(self):
        self.sub();self.assertEqual(self.sub(variant=Variant(2,'YEAR_1',256))['state'],'HOLD_IDEMPOTENCY_CONFLICT')
    def test_065_missing_variant_raw(self):
        self.assertEqual(self.sub(raw=None)['state'],'HOLD_SOURCE_INVALID')
    def test_066_rate_limit_department(self):
        self.fresh(global_dispatch_per_minute=10,department_dispatch_per_minute=1)
        self.sub('req-1000');self.sub('req-2000')
        self.lease(now=1001)
        self.assertEqual(self.lease(now=1002)[0]['state'],'HOLD_DEPARTMENT_RATE_LIMIT')
    def test_067_rate_limit_global(self):
        self.fresh(global_dispatch_per_minute=1,department_dispatch_per_minute=1)
        self.sub('req-1000');self.sub('req-2000',variant=Variant(2,'YEAR_1',256))
        self.lease(now=1001)
        self.assertEqual(self.lease(now=1002)[0]['state'],'HOLD_GLOBAL_RATE_LIMIT')
    def test_068_rate_reset_after_60s(self):
        self.fresh(global_dispatch_per_minute=1,department_dispatch_per_minute=1)
        self.sub('req-1000');self.sub('req-2000',variant=Variant(2,'YEAR_1',256))
        self.lease(now=1001)
        self.assertEqual(self.lease(now=1061)[0]['state'],'SIMULATED_LEASED_UNATTESTED_HOLD')
    def test_069_other_department_not_starved_by_department_cap(self):
        self.fresh(global_dispatch_per_minute=4,department_dispatch_per_minute=1)
        self.sub('req-1000');self.sub('req-2000')
        self.sub('req-3000',variant=Variant(2,'YEAR_1',256))
        self.lease(now=1001);r,t=self.lease(now=1002)
        self.assertEqual(r['state'],'SIMULATED_LEASED_UNATTESTED_HOLD')
        self.assertEqual(t['request_id'],'req-3000')
    def test_070_active_claim_not_expired_not_reclaimed(self):
        self.sub();self.lease();self.assertEqual(self.lease(now=1002)[0]['state'],'SIMULATED_IDLE_UNATTESTED_HOLD')
    def test_071_verify_state_integrity(self):
        self.sub();self.assertEqual(self.engine.verify()['state'],'SIMULATED_ACCOUNTING_CONSISTENT_UNATTESTED_HOLD')
    def test_072_verify_tamper_detects_bad_account(self):
        self.sub();db=sqlite3.connect(self.path);db.execute("UPDATE work SET cost_micro=-3");db.commit();db.close()
        self.assertEqual(self.engine.verify()['state'],'HOLD_LEDGER_METADATA_INTEGRITY')
    def test_073_status_after_restart(self):
        self.sub();engine=OfflineSummaryScheduler(self.path,self.limits)
        self.assertEqual(engine.status('req-1000')['simulation_queue_status'],'QUEUED')
    def test_074_claim_without_jobs(self):
        self.assertEqual(self.lease()[0]['state'],'SIMULATED_IDLE_UNATTESTED_HOLD')
    def test_075_missing_submit_payload_not_stored(self):
        self.sub(raw=b'garbage',sha=hashlib.sha256(b'garbage').hexdigest())
        self.assertEqual(self.engine.verify()['synthetic_jobs'],0)


# One independently named test for each of 84 audience/class/department variants.
def _make_variant_test(v):
    def test(self):
        ident=f'req-{v.key}'
        r=self.sub(ident=ident,variant=v)
        self.assertEqual(r['state'],'SIMULATED_QUEUED_UNATTESTED_HOLD')
        self.assertEqual(r['variant_key'],v.key)
        t=self.engine.claim(now=1001)[1]
        self.assertEqual(t['variant_key'],v.key)
        out=self.engine.finish(t,now=1002)
        secure(self,out)
        self.assertEqual(out['state'],'SIMULATED_DONE_UNATTESTED_HOLD')
        self.assertEqual(self.engine.verify()['synthetic_jobs'],1)
    return test
for _variant in VARIANTS:
    setattr(SchedulerTests, 'test_variant_'+_variant.key.replace('-', '_'), _make_variant_test(_variant))

if __name__=='__main__':unittest.main()