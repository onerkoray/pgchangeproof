"""Check replay boundaries using real signed 30-second runs and the full release set."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import endurance_review as e
import wal_watch as watch

SHORT = e.ROOT/"endurance-smoke"


class Endurance(unittest.TestCase):
    def setUp(self):
        self.d = json.loads((SHORT/"pg16.json").read_bytes())
        self.frame = self.d["samples"][0]

    def reject(self):
        with self.assertRaises(ValueError):
            e.summarize(self.d,16,30)

    def test_release(self):
        data = e.review()
        self.assertIs(data["admission"], False)
        self.assertIs(data["release_profile"], True)
        self.assertEqual(len(data["results"]),3)
        for row in data["results"]:
            self.assertEqual(len(row["windows"]),60)
            self.assertEqual(len(row["space"]["logical_bytes"]),101)
            self.assertGreater(row["delta"]["completed"],1)
            self.assertGreater(row["delta"]["autovacuum"],0)
            self.assertEqual(row["transactions"],sum(w["transactions"] for w in row["windows"]))

    def test_short_requires_explicit_profile(self):
        report = e.review(store=SHORT,seconds=30,space=None)
        self.assertIs(report["release_profile"],False)
        self.assertIs(report["admission"],False)
        with self.assertRaises(ValueError):
            e.review(store=SHORT,space=None)

    def test_wrong_key(self):
        with self.assertRaises(subprocess.CalledProcessError):
            e.review(store=SHORT,trust=e.ROOT/"keys/evidence-1.8.0.json",seconds=30,space=None)

    def test_tampered_snapshot(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td)
            for name in ("pg16.json","pg16.json.sig"):
                (path/name).write_bytes((SHORT/name).read_bytes())
            with (path/"pg16.json").open("ab") as out:
                out.write(b" ")
            cmd = [sys.executable,"-I",e.__file__,"--store",td,"--seconds","30"]
            p = subprocess.run(cmd,capture_output=True)
            self.assertEqual((p.returncode,p.stdout),(3,b""))

    def test_lost_ack(self):
        self.d["counts"][0] -= 1
        self.reject()

    def test_no_overlap_with_window(self):
        self.frame["elapsed_us"] = 1
        self.reject()

    def test_missing_latency(self):
        self.frame["us"].pop()
        self.reject()

    def test_incorrect_rank(self):
        self.frame["latency"]["p95_us"] += 1
        self.reject()

    def test_reset(self):
        self.d["final"]["wal_bytes"] = 0
        self.reject()

    def test_autovacuum_missing(self):
        for snap in (self.frame["stats"],self.d["final"]):
            snap["autovacuum"] = self.d["baseline"]["autovacuum"]
        self.reject()

    def test_checkpoint_version(self):
        pg18 = dict(self.d["final"],completed=0)
        e.snapshot(pg18,18)
        with self.assertRaises(ValueError):
            e.snapshot(pg18,17)

    def test_commit_or_abort_mismatch(self):
        for k,v in dict(markers=[1],uncommitted_visible=True,matched_rows=99999,redo=False,cycle=True).items():
            with self.subTest(field=k):
                old = self.d["recovery"][1][k]
                self.d["recovery"][1][k] = v
                self.reject()
                self.d["recovery"][1][k] = old

    def test_recovery_order(self):
        self.d["recovery"].reverse()
        self.reject()

    def test_failed_disk_probe(self):
        self.d["disk"]["readback"] = False
        self.reject()

    def test_profile(self):
        for k,v in dict(durable_settings=1, cleanup=False, engine="1.8.0", postgres="18.7",clients=3).items():
            with self.subTest(field=k):
                old = self.d[k]
                self.d[k] = v
                self.reject()
                self.d[k] = old

    def test_non_integral_counters(self):
        self.frame["stats"]["timed"] = False
        self.reject()

    def test_limits(self):
        for val in (0,29,31,7201):
            command = [e.CLI,"endurance","--pg","17","--seconds",str(val),"--scratch","."]
            p = subprocess.run(command,capture_output=True,timeout=5)
            self.assertEqual((p.returncode,p.stdout),(2,b""))

    def test_separate_binding(self):
        a = [dict(postgres=str(i),sha256="a",space={"sha256":"b"}) for i in (16,17,18)]
        signed = e.binding(a,1800)
        a[1]["space"]["sha256"] = "c"
        with self.assertRaises(ValueError):
            e.exact(signed,e.binding(a,1800))

    def test_segment_shape(self):
        raw = json.loads((e.SPACE/"pg16.json").read_bytes())
        e.retention(raw,16)
        for k,v in dict(segments=0,logical_bytes=4,elapsed_us=1,allocated_bytes=-1).items():
            bad = copy.deepcopy(raw)
            bad["frames"][20][k] = v
            with self.subTest(field=k), self.assertRaises(ValueError):
                e.retention(bad,16)
        raw["frames"].pop()
        with self.assertRaises(ValueError):
            e.retention(raw,16)

    @unittest.skipUnless(sys.platform.startswith("linux"),"Linux WAL metadata")
    def test_segment_reader(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            data = root/".tmpcontrol"/"data"
            wal = data/"pg_wal"
            wal.mkdir(parents=True,mode=0o700)
            data.chmod(0o700)
            (data/"PG_VERSION").write_text("17")
            self.assertEqual(watch.locate(root,17),wal)
            with self.assertRaises(ValueError):
                watch.locate(root,18)
            pin = watch.private(wal)
            file = wal/("0"*24)
            with file.open("wb") as f:
                f.truncate(16*1024**2)
            self.assertEqual(watch.sample(wal,pin)["segments"],1)
            (wal/("1"*24)).symlink_to(file)
            with self.assertRaises(ValueError):
                watch.sample(wal,pin)


if __name__=="__main__":
    unittest.main(verbosity=2)
