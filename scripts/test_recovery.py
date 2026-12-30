"""Exercise recovery, replay, progress accounting and signed profile boundaries."""
import json
import hashlib
import zipfile
import incident_review
import offline_recovery
import campaign_export
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import recovery_review as review
import soak_progress as progress
import promotion_review as promotion

SHORT = review.ROOT/"soak-smoke"


class Controls(unittest.TestCase):
    def test_short_set_requires_explicit_selection(self):
        report = review.review(store=SHORT, drills=SHORT/"drills", minutes=1, rounds=1)
        self.assertFalse(report["daily_profile"])
        self.assertFalse(report["admission"])
        with self.assertRaises(ValueError):
            review.review(store=SHORT,drills=SHORT/"drills",trust=review.TRUST)

    def test_untrusted_key(self):
        with self.assertRaises(subprocess.CalledProcessError):
            review.review(store=SHORT, drills=SHORT/"drills", trust=review.ROOT/"keys/evidence-1.9.0.json", minutes=1, rounds=1)

    def test_bad_set_signature_and_missing_drill(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"short"
            shutil.copytree(SHORT, path)
            (path/"set.json").write_bytes((path/"set.json").read_bytes() + b" ")
            with self.assertRaises(subprocess.CalledProcessError):
                review.review(store=path, drills=path/"drills", minutes=1, rounds=1)
            with self.assertRaises(ValueError):
                review.review(store=SHORT, drills=Path(tmp), minutes=1, rounds=1)

    def test_duplicate_drill(self):
        with tempfile.TemporaryDirectory() as tmp:
            for ext in (".json", ".json.sig"):
                for i in (1,2):
                    shutil.copyfile(SHORT/"drills"/("pg16-r1"+ext),Path(tmp)/(f"pg16-r{i}"+ext))
            with self.assertRaises(subprocess.CalledProcessError):
                review.review(store=SHORT, drills=Path(tmp), minutes=1, rounds=2)

    def reject(self, paths, workload=False):
        src = SHORT/"pg16.json" if workload else SHORT/"drills"/"pg16-r1.json"
        for path, value in paths:
            with self.subTest(path=path):
                record = json.loads(src.read_bytes())
                node = record
                *parents, key = [int(p) if p.isdigit() else p for p in path.split(".")]
                for k in parents:
                    node = node[k]
                self.assertNotEqual(json.dumps(node[key]),json.dumps(value))
                node[key] = value
                with self.assertRaises(ValueError):
                    if workload:
                        review.soak(record,16,1)
                    else:
                        review.drill(record,16)

    def test_incomplete_or_invalid_window(self):
        self.reject([("seconds",86400),("samples",[]),("samples.0.counts.2",0),
                     ("samples.0.latency.p99_us",0),("samples.0.elapsed_us",100),
                     ("samples.0.latency.count",1),("samples.0.runner_kib",False),
                     ("samples.0.stats.wal_bytes",0),("counts.3",1),
                     ("elapsed_us",1000),("cleanup",False),("recovery",[])],True)

    def test_replica_must_lag_then_reconcile(self):
        self.reject([("lag.gap_bytes.2",0),("lag.pause_us",999999),("lag.matched",False),
                     ("lag.stale_marker",2),("lag.remaining_to_fence_bytes",1),
                     ("lag.received",False),("lag.read_only_sqlstate","00000")])

    def test_fenced_promotion_and_durability(self):
        self.reject([("failover.new_timeline",1),("failover.fenced",False),
                     ("failover.restarted.total",25000),("failover.writable",False),
                     ("failover.promoted.sha256","f"*64),("failover.through_write_us",1)])

    def test_archive_backup_and_target_integrity(self):
        self.reject([("backup.logical.rows",49999),("backup.physical.markers",[True]),
                     ("backup.damaged_copy_rejected",False),("backup.verified",False),
                     ("backup.manifest_sha256","0"),("pitr.missing_archive_rejected",False),
                     ("pitr.timestamp.writable",False),("pitr.named.state.markers",[1,2,3]),
                     ("pitr.timestamp.state.sha256","0"*64),("pitr.expected.total",25000),
                     ("postgres","17.12"),("engine","1.9.0"),("cleanup",0)])


class Progress(unittest.TestCase):
    def test_replay_cannot_qualify(self):
        data=progress.summarize(review.ROOT/"diagnostics/interrupted")
        self.assertEqual(data,json.loads((review.ROOT/"docs/interrupted-200.json").read_bytes()))
        self.assertEqual(data["common_minutes"],160)
        self.assertFalse(data["reconciled"] or data["admission"] or data["daily_profile"])

    def test_gaps_duplicates_corruption(self):
        records=(review.ROOT/"diagnostics/interrupted/progress-16.jsonl").read_bytes().splitlines(True)
        first,second,third=records[:3]
        for raw in (first+third, first+first, second+first, first[:-1], first+b"{}\n",
                    first+second.replace(b'"minute":2',b'"minute":2,"minute":2')):
            with self.assertRaises(ValueError):
                progress.inspect_stream(raw,16)

    def test_short_set_is_rejected_by_default_cli(self):
        run=subprocess.run([sys.executable,"-I",review.ROOT/"scripts/recovery_review.py",
                            "--store",SHORT,"--drills",SHORT/"drills","--pubkey",review.TRUST],capture_output=True)
        self.assertEqual(run.returncode,3)
        self.assertEqual(run.stdout,b"")
        self.assertEqual(run.stderr,b"Invalid, incomplete or untrusted recovery evidence.\n")


class Promotion(unittest.TestCase):
    def test_paired_timings(self):
        result=promotion.review()
        self.assertFalse(result["admission"])
        self.assertEqual(result,json.loads((review.ROOT/"docs/promotion-200.json").read_bytes()))
        self.assertEqual(sum(s["trials"] for r in result["results"] for s in r["settings"]),36)

    def test_invalid_trial(self):
        for key,value in [("pair",2),("markers",[1]),("timeline",1),("retry_ms",250),
                          ("fence_us",True),("through_write_us",1)]:
            with self.subTest(key=key):
                raw=json.loads((review.ROOT/"promotion-recordings/pg17.json").read_bytes())
                raw["results"][0][key]=value
                with self.assertRaises(ValueError):
                    promotion.observations(raw,17)


class Incident(unittest.TestCase):
    def test_signed_interruption(self):
        data=incident_review.review()
        self.assertEqual(data,json.loads((review.ROOT/"docs/incident-200.json").read_bytes()))
        self.assertFalse(data["admission"] or data["daily_profile"])
        self.assertEqual(sum(x["recovered_updates"] for x in data["results"]),590583)

    def test_ledger_or_progress_mismatch(self):
        stream=incident_review.STORE/"progress-16.jsonl"
        trace=progress.inspect_stream(stream.read_bytes(),16)
        for key,value in [("rows_sha256","0"*64),("redo",False),("bad_checksums",1),
                          ("progress_sha256","a"*64),("tail_updates",0),("daily_profile",True),
                          ("recovered_clients",[1,1,1,1]),("marker_rows",1)]:
            with self.subTest(key=key):
                receipt=json.loads((incident_review.STORE/"recovery-16.json").read_bytes())
                receipt[key]=value
                with self.assertRaises(ValueError):
                    offline_recovery.validate(receipt,trace)

    def test_inverse_permutation(self):
        counts=[1,3,25000,25017]
        rows=[0]*100000
        for client,n in enumerate(counts):
            for ix in range(n):
                rows[client+4*((ix*7919)%25000)]+=1
        raw="".join(f"{i+1}\t{n}\tt\n" for i,n in enumerate(rows)).encode()
        self.assertEqual(hashlib.sha256(raw).hexdigest(),offline_recovery.expected_hash(counts))


class Campaign(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dest=Path(tmp.name)/"proof.zip"
        self.base=Path(tmp.name)/"canary"
        shutil.copytree(review.ROOT/"canary",self.base)
        self.pin=hashlib.sha256((self.base/"lab.pub").read_bytes()).hexdigest()

    def export(self):
        return campaign_export.export(self.base,"canary",self.pin,self.dest)

    def test_bound_export(self):
        (self.base/"local-only.key").write_text("sensitive")
        (self.base/"soak"/"notes.txt").write_text("local")
        result=self.export()
        self.assertFalse(result["daily_profile"] or result["admission"])
        self.assertEqual(result["files"],28)
        with zipfile.ZipFile(self.dest) as z:
            self.assertNotIn("local-only.key",z.namelist())
            self.assertNotIn("soak/notes.txt",z.namelist())
        other=self.dest.with_name("again.zip")
        campaign_export.export(self.base,"canary",self.pin,other)
        self.assertEqual(self.dest.read_bytes(),other.read_bytes())
        with self.assertRaises(ValueError):
            self.export()

    def test_profile_replay(self):
        with self.assertRaises(ValueError):
            campaign_export.export(self.base,"daily",self.pin,self.dest)
        self.assertFalse(self.dest.exists())

    def test_pin_substitution(self):
        self.pin="0"*64
        with self.assertRaises(ValueError):
            self.export()
        self.assertFalse(self.dest.exists())

    def test_mutated_summary(self):
        (self.base/"review.json").write_text("{}")
        with self.assertRaises(ValueError):
            self.export()
        self.assertFalse(self.dest.exists())

    def test_symlink_rejected(self):
        path=self.base/"drills"
        original=path.rename(self.base/"elsewhere")
        try:
            path.symlink_to(original,target_is_directory=True)
        except OSError:
            self.skipTest("Symlinks unavailable")
        with self.assertRaises(ValueError):
            self.export()


class Daily(unittest.TestCase):
    def test_complete_signed_day(self):
        self.assertTrue((review.STORE/'set.json.sig').is_file(), 'Signed daily set pending')
        data = review.review()
        self.assertTrue(data["daily_profile"])
        self.assertFalse(data["admission"])
        for row in data["results"]:
            self.assertEqual([h["minutes"] for h in row["hours"]],[60]*24)
            self.assertEqual(sum(h["updates"] for h in row["hours"]),sum(row["counts"]))
            self.assertEqual(len(row["drills"]),3)
            self.assertGreaterEqual(row["elapsed_us"],86400000000)
            self.assertGreaterEqual(row["min_per_minute"],4)
            self.assertEqual(row["verified_rows"],100000)


if __name__ == "__main__":
    unittest.main()
