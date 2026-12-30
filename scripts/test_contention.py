"""Release-profile controls. No server is needed for signed replay."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import contention_review as c


class Contention(unittest.TestCase):
    def setUp(self):
        self.d = json.loads((c.STORE/"pg16.json").read_bytes())

    def reject(self):
        with self.assertRaises(ValueError):
            c.summarize(self.d,16)

    def test_complete(self):
        report = c.review()
        self.assertIs(report["admission"], False)
        self.assertEqual(len(report["results"]), 3)
        for r in report["results"]:
            self.assertEqual((r["reads"],r["writes"],r["final_sum"]),(99840,59904,60919))
            self.assertEqual(len(r["groups"]), 6)

    def test_cli_limits(self):
        for name, value in (("rows",99999),("rows",10000001),("hold-seconds",2),
                            ("hold-seconds",121),("operations",31),("operations",513)):
            proc = subprocess.run([c.CLI,"contention","--pg","18","--"+name,str(value)],
                                  capture_output=True,timeout=5)
            self.assertEqual((proc.returncode,proc.stdout),(2,b""))

    def test_rank_boundaries(self):
        self.assertEqual(c.ranks(list(reversed(range(1,101)))), dict(p50_us=50,p95_us=95,p99_us=99))

    def test_no_common_interval(self):
        r = self.d["groups"][0]["rounds"][0]
        r["workers"][0]["start_us"] = min(w["end_us"] for w in r["workers"])
        self.reject()

    def test_lost_write(self):
        self.d["committed_updates"] -= 1
        self.d["final_sum"] -= 1
        self.reject()

    def test_cardinality(self):
        self.d["verified_keys"] += 1
        self.reject()

    def test_wrong_role(self):
        self.d["groups"][0]["rounds"][0]["workers"][1]["writer"] = True
        self.reject()

    def test_no_retry(self):
        self.d["deadlocks"][1]["after_retry"] = [3,3]
        self.reject()

    def test_double_abort(self):
        self.d["deadlocks"][0]["victims"] = 2
        self.reject()

    def test_incomplete_trace(self):
        self.d["groups"][1]["rounds"][2]["workers"][0]["us"].pop()
        self.reject()

    def test_duration_and_isolation(self):
        for k,v in dict(age_us=[1,1], wait_us=[1,1], both_blocked_polls=0,
                        dirty_reads=False, final=[1001,1001,1], ddl_applied=True,
                        snapshot_values=[0,1], timeout_sqlstate="57014").items():
            with self.subTest(field=k):
                prev = self.d["long"][k]
                self.d["long"][k] = v
                self.reject()
                self.d["long"][k] = prev

    def test_duplicate_field(self):
        with self.assertRaises(ValueError):
            json.loads('{"rows":1,"rows":2}',object_pairs_hook=c.unique)

    def test_profile(self):
        for k,v in dict(rows=100000, postgres="18.1", engine="1.7.0", cleanup=False).items():
            prev = self.d[k]
            self.d[k] = v
            self.reject()
            self.d[k] = prev

    def test_wrong_pin(self):
        with self.assertRaises(subprocess.CalledProcessError):
            c.review(trust=c.ROOT/"keys/evidence-1.7.0.json")

    def test_modified_bytes_and_missing_files(self):
        with tempfile.TemporaryDirectory() as td:
            store = Path(td)
            for p in c.STORE.glob("pg16.json*"):
                (store/p.name).write_bytes(p.read_bytes())
            with self.assertRaises(ValueError):
                c.review(store)
            with (store/"pg16.json").open("ab") as f:
                f.write(b" ")
            with self.assertRaises(subprocess.CalledProcessError):
                c.review(store)
            run = subprocess.run([sys.executable,"-I",c.__file__,"--store",td],capture_output=True)
            self.assertEqual((run.returncode,run.stdout),(3,b""))


if __name__ == "__main__":
    unittest.main()
