"""Synthetic T112 tests prove the source-binding gate fails closed.

No Azure services, personal data or real app product source are used.
"""
import copy
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from assurance.t112_source_binding import SCHEMA, evaluate_source_binding, load_manifest


def run(root, *args):
    p = subprocess.run(['git', '-C', str(root), *args], capture_output=True, text=True)
    if p.returncode:
        raise RuntimeError(p.stderr)
    return p.stdout.strip()


class ProductSourceBindingGate(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        run(self.root, 'init', '-q')
        run(self.root, 'config', 'user.name', 'T112 Synthetic')
        run(self.root, 'config', 'user.email', 'synthetic@example.invalid')
        self.entries = []
        for component in ('web', 'api', 'worker'):
            name = f'src/{component}/entry.py'
            f = self.root/name
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(f'# synthetic {component}\n', encoding='utf-8')
            self.entries.append({'component':component,'path':name,'sha256':hashlib.sha256(f.read_bytes()).hexdigest()})
        run(self.root, 'add', '.')
        run(self.root, 'commit', '-qm', 'synthetic source fixture')
        self.manifest = {'schema':SCHEMA,'repository':'https://github.com/example/nonprod-fixture',
                         'commit':run(self.root,'rev-parse','HEAD'), 'entries':self.entries}

    def check_reason(self, expected, manifest=None, root=None):
        r = evaluate_source_binding(self.root if root is None else root,
                                    self.manifest if manifest is None else manifest)
        self.assertEqual(r['reason'], expected)
        self.assertEqual(r['release_gate'], 'NO_GO')
        self.assertEqual(r['real_sut_execution'], 'NOT_EXECUTED')

    def test_01_absence_is_blocked(self):
        self.assertEqual(evaluate_source_binding()['source_binding'], 'BLOCKED')

    def test_02_synthetic_clean_git_bytes_are_verified_only(self):
        result = evaluate_source_binding(self.root, self.manifest)
        self.assertEqual(result['source_binding'], 'SOURCE_BYTES_VERIFIED_OFFLINE')
        self.assertEqual(result['real_sut_execution'], 'NOT_EXECUTED')
        self.assertEqual(result['formal_st_approval'], 'NOT_APPROVED')
        self.assertEqual(result['release_gate'], 'NO_GO')

    def test_03_wrong_commit_rejected(self):
        m=copy.deepcopy(self.manifest);m['commit']='0'*40
        self.check_reason('GIT_HEAD_MISMATCH_OR_UNAVAILABLE',m)

    def test_04_missing_worker_rejected(self):
        m=copy.deepcopy(self.manifest);m['entries']=[x for x in m['entries'] if x['component']!='worker']
        self.check_reason('THREE_COMPONENT_BINDINGS_REQUIRED',m)

    def test_05_wrong_digest_rejected(self):
        m=copy.deepcopy(self.manifest);m['entries'][1]['sha256']='0'*64
        self.check_reason('SOURCE_SHA256_MISMATCH',m)

    def test_06_terraform_test_code_cannot_pass_as_product(self):
        m=copy.deepcopy(self.manifest);m['entries'][0]['path']='tests/test_web_sso_contract.py'
        self.check_reason('NON_PRODUCT_OR_UNSAFE_PATH',m)

    def test_07_path_traversal_rejected(self):
        m=copy.deepcopy(self.manifest);m['entries'][1]['path']='src/api/../../etc/secrets.py'
        self.check_reason('NON_PRODUCT_OR_UNSAFE_PATH',m)

    def test_08_untracked_changes_rejected(self):
        (self.root/'untracked.txt').write_text('oops', encoding='utf-8')
        self.check_reason('SOURCE_WORKTREE_NOT_CLEAN')

    def test_09_symlink_rejected(self):
        p=self.root/'src/worker/entry.py';p.unlink();p.symlink_to(self.root/'src/api/entry.py')
        self.check_reason('SOURCE_WORKTREE_NOT_CLEAN')

    def test_10_duplicate_source_entries_rejected(self):
        m=copy.deepcopy(self.manifest);m['entries'].append(copy.deepcopy(m['entries'][0]))
        self.check_reason('DUPLICATE_SOURCE_PATH',m)

    def test_11_schema_mismatch_rejected(self):
        m=copy.deepcopy(self.manifest);m['schema']='T111'
        self.check_reason('INVALID_MANIFEST_SCHEMA',m)

    def test_12_duplicate_manifest_json_keys_rejected(self):
        p=self.root.parent/'t112_dupe.json'
        # Do not modify the repo's worktree. The path is a temporary location.
        p.write_text('{"schema":1,"schema":2}', encoding='utf-8')
        self.addCleanup(lambda: p.unlink(missing_ok=True))
        with self.assertRaises(ValueError):load_manifest(p)


if __name__ == '__main__':
    unittest.main()
