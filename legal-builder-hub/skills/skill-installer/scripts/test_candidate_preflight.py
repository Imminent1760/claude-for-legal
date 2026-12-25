import copy
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import warnings
import zipfile

from candidate_preflight import digest, expected_members, snapshot_check, source_check, MAX_FILES, MAX_MEMBER
from policy_preflight import validate

POLICY = b'mode: restrictive\nregistries: [https://github.com/Registry/skills]\npublishers: [Registry, Publisher]\nconnectors: []\nlicenses: [MIT]\n'
SOURCE = {'registry':'https://github.com/Registry/skills','repository':'https://github.com/Publisher/project','publisher':'Publisher','commit':'a'*40}
SCRIPT = Path(__file__).with_name('candidate_preflight.py')
MEMBERS = [('SKILL.md', b'candidate text\n', '100644'), ('references/note.md',b'note\n','100644')]


def fixture(members=MEMBERS):
    stream=io.BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', UserWarning)
        with zipfile.ZipFile(stream,'w',compression=zipfile.ZIP_STORED) as archive:
            for name,raw,mode in members:
                info=zipfile.ZipInfo(name);info.create_system=3;info.external_attr=int(mode,8)<<16
                archive.writestr(info,raw)
    raw=stream.getvalue()
    manifest={'schema':1,'source':SOURCE,'archive':digest(raw),'members':[{'path':n,'mode':m,**digest(b)} for n,b,m in members]}
    return raw,manifest


class CandidateTests(unittest.TestCase):
    def setUp(self):self.policy=validate(POLICY)['policy']
    def check(self, raw, manifest, source=SOURCE):
        record=json.dumps(manifest).encode()
        return snapshot_check(self.policy,source,record,hashlib.sha256(record).hexdigest(),raw)
    def test_source_match(self):
        r=source_check(self.policy,SOURCE)
        self.assertEqual(r['status'],'SOURCE_MEMBERSHIP_MATCH'); self.assertFalse(r['adoption_authorized']); self.assertFalse(r['source_authenticity_verified'])
    def test_restrictive_membership(self):
        for keys in [('registries',),('publishers',)]:
            p=copy.deepcopy(self.policy)
            for k in keys:p[k]=[]
            self.assertEqual(source_check(p,SOURCE)['status'],'BLOCKED_SOURCE')
    def test_both_publishers(self):
        for p in ('Registry','Publisher'):
            policy=copy.deepcopy(self.policy);policy['publishers'].remove(p)
            self.assertEqual(source_check(policy,SOURCE)['status'],'BLOCKED_SOURCE')
    def test_permissive_requires_review(self):
        p=copy.deepcopy(self.policy);p['mode']='permissive';p['registries']=[]
        r=source_check(p,SOURCE);self.assertEqual(r['status'],'OFF_LIST_REVIEW_REQUIRED');self.assertFalse(r['adoption_authorized'])
    def test_invalid_source(self):
        variants=[('registry','https://github.com/Registry/skills?x=y'),('registry','https://github.com/Registry/skills/'),('registry','https://github.com/Registry/..'),('registry','https://github.com.evil/Registry/skills'),('repository','https://github.com/Publisher/project.git'),('repository','https://github.com/Other/project'),('publisher','Other'),('commit','main'),('commit','a'*39),('commit','G'*40),('commit','0'*40)]
        for key,value in variants:
            s={**SOURCE,key:value}
            with self.subTest(key=key,value=value),self.assertRaises(ValueError):source_check(self.policy,s)
    def test_exact_snapshot(self):
        raw,m=fixture();r=self.check(raw,m)
        self.assertEqual(r['snapshot']['status'],'EXACT_SNAPSHOT_MATCH');self.assertEqual(r['snapshot']['member_count'],2);self.assertFalse(r['adoption_authorized'])
    def test_untrusted_manifest_identity(self):
        raw,m=fixture(); record=json.dumps(m).encode()
        with self.assertRaises(ValueError):snapshot_check(self.policy,SOURCE,record,'0'*64,raw)
    def test_manifest_scope_and_duplicate(self):
        raw,m=fixture();m['source']={**SOURCE,'commit':'b'*40}
        with self.assertRaises(ValueError):self.check(raw,m)
        raw,m=fixture();record=json.dumps(m).replace('"schema": 1','"schema": 1, "schema": 1').encode()
        with self.assertRaises(ValueError):snapshot_check(self.policy,SOURCE,record,hashlib.sha256(record).hexdigest(),raw)
    def test_archive_identity(self):
        raw,m=fixture()
        with self.assertRaises(ValueError):self.check(raw+b'x',m)
    def test_member_inventory(self):
        raw,m=fixture();m['members'].pop()
        with self.assertRaises(ValueError):self.check(raw,m)
        raw,m=fixture();m['members'].append({'path':'extra.md','mode':'100644',**digest(b'extra')})
        with self.assertRaises(ValueError):self.check(raw,m)
    def test_member_hash_mode_size(self):
        for key,value in [('sha256','0'*64),('mode','100755'),('size_bytes',100),('size_bytes',True)]:
            raw,m=fixture();m['members'][0][key]=value
            with self.subTest(key=key,value=value),self.assertRaises(ValueError):self.check(raw,m)
    def test_path_conflicts(self):
        for name in ('../x','/x','a\\b','C:x','a//b','a/./b','a/../b','a\0b','skill.md','SKILL.md/x','references','REFERENCES/other.md','a／b','a.','a /x'):
            raw,m=fixture();m['members'].append({'path':name,'mode':'100644',**digest(b'x')})
            with self.subTest(name=name),self.assertRaises(ValueError):self.check(raw,m)
    def test_duplicate_zip_and_symlink(self):
        raw,m=fixture(MEMBERS+[MEMBERS[0]]);m['members'].pop()
        with self.assertRaises(ValueError):self.check(raw,m)
        raw,m=fixture([('SKILL.md',b'candidate','120777')]);m['members'][0]['mode']='100644'
        with self.assertRaises(ValueError):self.check(raw,m)
    def test_limits(self):
        raw,m=fixture();m['members'][0]['size_bytes']=MAX_MEMBER+1
        with self.assertRaises(ValueError):self.check(raw,m)
        with self.assertRaises(ValueError):expected_members([{}]*(MAX_FILES+1))
    def test_cli_and_changed_policy(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'policy.yaml';p.write_bytes(POLICY)
            args=[sys.executable,str(SCRIPT),str(p),'--expect-policy-sha256',hashlib.sha256(POLICY).hexdigest()]
            for k,v in SOURCE.items():args+=['--'+k,v]
            r=subprocess.run(args,capture_output=True);self.assertEqual(r.returncode,0);self.assertFalse(json.loads(r.stdout)['adoption_authorized'])
            raw,m=fixture();manifest=Path(tmp)/'manifest.json';manifest.write_text(json.dumps(m));archive=Path(tmp)/'snapshot.zip';archive.write_bytes(raw)
            r=subprocess.run(args+['--manifest',str(manifest),'--expect-manifest-sha256',hashlib.sha256(manifest.read_bytes()).hexdigest(),'--archive',str(archive)],capture_output=True)
            self.assertEqual(r.returncode,0);self.assertEqual(json.loads(r.stdout)['snapshot']['member_count'],2)
            p.write_bytes(POLICY+b'# changed\n');r=subprocess.run(args,capture_output=True);self.assertEqual(r.returncode,2);self.assertEqual(json.loads(r.stdout)['status'],'BLOCKED')

if __name__=='__main__':unittest.main(verbosity=2)
