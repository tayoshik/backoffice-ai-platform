"""Synthetic-only local Git graph tests; no remote access or mutation of user repo."""
from __future__ import annotations
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'audit_stacked_pr_snapshot.py'
spec = importlib.util.spec_from_file_location('audit_stacked_pr_snapshot', SCRIPT)
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


class TestSnapshot(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='synthetic-pr-graph-')
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name)
        self.g('init', '-q', '-b', 'main')
        self.g('config', 'user.email', 'synthetic@example.invalid')
        self.g('config', 'user.name', 'Synthetic Test')
        self.write('README', 'base\n')
        self.commit('init')
        main = self.g('rev-parse', 'HEAD')
        self.g('update-ref', 'refs/remotes/origin/main', main)
        names={1:'feature/foundation',2:'docs/triage',4:'feature/actor',5:'feature/workload',6:'audit/t112',7:'audit/t113',8:'audit/t114',9:'audit/t115',10:'audit/t116',11:'audit/t117',12:'audit/t118'}
        parents={1:None,2:None,4:None,5:1,6:5,7:6,8:7,9:8,10:9,11:10,12:11}
        heads={}
        self.records=[]
        for n, name in names.items():
            base = heads[parents[n]] if parents[n] else main
            self.g('checkout', '-q', '-B', name, base)
            if n==4 or n==5:
                self.write('assurance/actor_tdd/actor_cases.mjs', 'identical synthetic actor catalog\n')
            self.write(f'fixtures/pr{n}.txt', f'change from PR {n}\n')
            self.commit(f'PR{n}')
            head=self.g('rev-parse','HEAD')
            heads[n]=head
            self.g('update-ref', 'refs/remotes/origin/'+name, head)
            self.records.append(dict(number=n,branch=name,base_sha=base,head_sha=head))
        self.main=main
        self.manifest=dict(schema=audit.SCHEMA,repository='tayoshik/backoffice-ai-platform',main_sha=main,prs=self.records)

    def g(self,*args):
        p=subprocess.run(['git','-C',str(self.repo),*args],text=True,capture_output=True,check=True)
        return p.stdout.strip()

    def write(self,path,content):
        p=self.repo/path
        p.parent.mkdir(parents=True,exist_ok=True)
        p.write_text(content,encoding='utf-8')

    def commit(self,msg):
        self.g('add','--all');self.g('commit','-qm',msg)

    def test_good_pinned_stack_is_not_merge_approval(self):
        result=audit.inspect(self.repo,self.manifest)
        self.assertEqual('PASS_PINNED_SNAPSHOT_ONLY',result['status'])
        self.assertFalse(result['merge_authorized'])
        self.assertEqual('NO_GO',result['release'])
        self.assertEqual(8,result['stacked_edges_verified'])

    def test_changed_main_ref_fails_closed(self):
        self.g('update-ref','refs/remotes/origin/main',self.records[0]['head_sha'])
        with self.assertRaisesRegex(audit.Blocked,'MAIN_HEAD_DRIFT'):
            audit.inspect(self.repo,self.manifest)

    def test_changed_child_ref_fails_closed(self):
        self.g('update-ref','refs/remotes/origin/audit/t118',self.records[9]['head_sha'])
        with self.assertRaisesRegex(audit.Blocked,'PR_12_HEAD_DRIFT'):
            audit.inspect(self.repo,self.manifest)

    def test_parent_pin_tampering_fails_closed(self):
        self.manifest['prs'][4]['base_sha']=self.main
        with self.assertRaisesRegex(audit.Blocked,'PINNED_PARENT_MISMATCH'):
            audit.inspect(self.repo,self.manifest)

    def test_duplicate_manifest_keys_fail(self):
        with self.assertRaisesRegex(audit.Blocked,'DUPLICATE_MANIFEST_KEYS'):
            json.loads('{"schema":"one","schema":"two"}',object_pairs_hook=audit._unique_keys)

    def test_unauthorized_extra_manifest_field_fails(self):
        self.manifest['approved']=True
        with self.assertRaisesRegex(audit.Blocked,'INVALID_MANIFEST'):
            audit.inspect(self.repo,self.manifest)


if __name__=='__main__':unittest.main()
