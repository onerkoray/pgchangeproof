"""Reject invalid quorum evidence, journal truncation and short promotion inputs."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0,str(Path(__file__).resolve().parent))
import campaign_export
import journal
import quorum_review as q

SMOKE=q.ROOT/"smoke-230"
SMOKE_PIN="888f49ad0accc6034a4e9a7b6a1000289e2c8298a41056c90e458e323b18797d"


class Rehearsals(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp=Path(tmp.name)

    def test_replay(self):
        result=q.review()
        self.assertFalse(result["admission"] or result["daily_profile"])
        self.assertEqual(result["journal"]["common_minutes"],10)
        self.assertTrue(result["matched_samples"])

    def test_snapshot_requires_extension(self):
        from snapshot_journal import snapshot
        first=journal.digest((q.CANARY/"journal/0002/record.json").read_bytes())
        out=self.tmp/"snapshot"
        result=snapshot(q.CANARY,out,q.PIN,10,first)
        self.assertEqual(sorted(x.name for x in out.iterdir()),["journal","lab.pub"])
        self.assertEqual(journal.review(out/"journal",out/"lab.pub",q.PIN,10),result)
        for head in [result["head_sha256"],"0"*64]:
            with self.assertRaises(ValueError):
                snapshot(q.CANARY,self.tmp/"later",q.PIN,10,head)
            self.assertFalse((self.tmp/"later").exists())

    def test_unsafe_quorum(self):
        data=json.loads((q.STORE/"pg16.json").read_bytes())
        for key,value in dict(members=[2,1,1,1],rows=[1000,1001,1001,1002],commit="on",
                              admission=True,stale_rejected=False,duplicate_suppressed=False,
                              waiting_us=1999999,postgres="17.1",sync_wait_observed=False,
                              one_ack_us=True,unfenced_rejected=False,unexpected=True).items():
            with self.subTest(key=key),self.assertRaises(ValueError):
                q.validate(dict(data,**{key:value}),16)

    def test_swapped_signature(self):
        dst=shutil.copytree(q.STORE,self.tmp/"quorum")
        shutil.copyfile(dst/"pg17.json.sig",dst/"pg18.json.sig")
        with self.assertRaises(subprocess.CalledProcessError):
            q.review(store=dst)

    def test_pin_and_day(self):
        for pin,total in [(q.PIN,1440),("0"*64,10)]:
            with self.assertRaises(ValueError):
                journal.reconcile(q.CANARY,pin,total)

    def test_torn_tail(self):
        run=shutil.copytree(q.CANARY,self.tmp/"copy")
        args=(run/"journal",run/"lab.pub",q.PIN,10)
        head=journal.review(*args)["head_sha256"]
        shutil.rmtree(run/"journal/0010")
        prefix=journal.review(*args)
        self.assertEqual(prefix["common_minutes"],8)
        self.assertFalse(prefix["admission"] or prefix["daily_profile"] or prefix["reconciled"])
        with self.assertRaises(ValueError):
            journal.review(*args,expected_head=head)
        with self.assertRaises(ValueError):
            journal.reconcile(run,q.PIN,10)

    def test_missing_middle(self):
        run=shutil.copytree(q.CANARY,self.tmp/"copy")
        shutil.rmtree(run/"journal/0004")
        with self.assertRaises(ValueError):
            journal.reconcile(run,q.PIN,10)

    def test_linked_drills(self):
        run=shutil.copytree(q.CANARY,self.tmp/"copy")
        path=run/"drills"
        old=path.rename(self.tmp/"old")
        try:
            path.symlink_to(old,target_is_directory=True)
        except OSError:
            self.skipTest("Directory links unavailable")
        with self.assertRaises(ValueError):
            journal.reconcile(run,q.PIN,10)

    def test_changed_bytes(self):
        run=shutil.copytree(q.CANARY,self.tmp/"copy")
        path=run/"journal/0004/pg18.jsonl"
        path.write_bytes(b" "+path.read_bytes())
        with self.assertRaises(ValueError):
            journal.reconcile(run,q.PIN,10)

    def test_no_candidate_substitution(self):
        digest=json.loads((SMOKE/"binding.json").read_bytes())["binary_sha256"]
        journal.reconcile(SMOKE,SMOKE_PIN,1,binary=digest)
        with self.assertRaises(ValueError):
            journal.reconcile(SMOKE,SMOKE_PIN,1,binary="0"*64)

    def test_portable_bound_smoke(self):
        path=self.tmp/"verified.zip"
        result=campaign_export.export(SMOKE,"smoke",SMOKE_PIN,path)
        self.assertFalse(result["admission"] or result["daily_profile"])
        with zipfile.ZipFile(path) as z:
            self.assertIn("binding.json.sig",z.namelist())
            self.assertIn("journal/0001/pg16.jsonl",z.namelist())
            self.assertFalse(any(x.endswith(".key") for x in z.namelist()))
        with self.assertRaises((ValueError,OSError)):
            campaign_export.export(SMOKE,"daily",SMOKE_PIN,self.tmp/"daily.zip")


if __name__=="__main__":
    unittest.main()
