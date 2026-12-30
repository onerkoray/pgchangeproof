"""Stress evidence, threshold and recommendation regression tests."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
import advice
import stress_review as s
from matrix_240 import STORE, TRUST


def metrics(delay, rate=1000):
    return {"p95_us":delay,"qps":rate}


def compare(delays, rates=None):
    if rates is None:
        rates = [1000]*len(delays)
    return s.assess([(metrics(1000),metrics(x,y)) for x,y in zip(delays,rates,strict=True)],1000,2000,2000)


class Analyzer(unittest.TestCase):
    def test_nearest_rank_and_duration(self):
        row = s.window(dict(latency_us=list(range(100,0,-1)),elapsed_us=100000,blocked=0),100)
        self.assertEqual(row,dict(p50_us=50,p95_us=95,p99_us=99,qps=1000))

    def test_threshold_equality(self):
        self.assertEqual(compare([2000]*5,[800]*5)["state"],"within_tolerance")
        self.assertEqual(compare([2001]*5)["state"],"regression")
        self.assertEqual(compare([1000]*5,[799]*5)["state"],"regression")

    def test_outlier_and_quorum(self):
        self.assertEqual(compare([1000]*4+[99999])["state"],"unstable")
        self.assertEqual(compare([3000]*3+[1000]*2)["state"],"unstable")
        self.assertEqual(compare([3000]*4+[1000])["state"],"regression")

    def test_high_variance(self):
        out = compare([1100,4000,7000,12000,18000])
        self.assertEqual(out["latency_us"]["state"],"unstable")

    def test_signed_matrix(self):
        result=s.review()
        self.assertIs(result["admission"],False)
        for db in result["results"]:
            self.assertEqual((db["rows"],db["repeats"],db["queries"]),(1000000,5,64))
            self.assertEqual([t["clients"] for t in db["tiers"]],[8,32,64])
            for tier in db["tiers"]:
                codes={a["code"] for a in tier["advice"]}
                self.assertTrue({"LOOKUP_PATH_LOST","LOCK_DRILL"} <= codes)
                self.assertEqual(tier["blocked"],tier["clients"])
                self.assertGreater(tier["plan_blocks"][1],tier["plan_blocks"][0])
                self.assertEqual(tier["comparisons"]["index_loss"]["state"],"regression")

    def test_invalid_shapes_and_cross_version(self):
        doc=json.loads((s.STORE/"pg16.json").read_bytes())
        with self.assertRaises(ValueError):
            s.summarize(doc,17)
        for key,value in [("queries",33),("tiers",[]),("repeats",4),("runtime","docker"),("rows",True)]:
            with self.assertRaises(ValueError):
                s.summarize(dict(doc,**{key:value}),16)
        doc["tiers"][0]["lock"]["blocked"]=7
        with self.assertRaises(ValueError):
            s.summarize(doc,16)

    def test_incomplete_samples(self):
        for values in ([0],[True],[101],[1,2]):
            with self.assertRaises(ValueError):
                s.window(dict(elapsed_us=100,latency_us=values,blocked=0),1)

    def test_modified_or_cross_signed_file(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            for src in s.STORE.iterdir():
                shutil.copyfile(src,root/src.name)
            file=root/"pg16.json"
            data=file.read_bytes()
            file.write_bytes(data+b" ")
            with self.assertRaises(subprocess.CalledProcessError):
                s.review(root)
            file.write_bytes(data)
            shutil.copyfile(root/"pg17.json.sig",root/"pg16.json.sig")
            with self.assertRaises(subprocess.CalledProcessError):
                s.review(root)


class Recommendations(unittest.TestCase):
    def test_docker_outcomes(self):
        for pg in (16,17,18):
            for case in ("accepted","rejected"):
                folder = STORE/("docker"+str(pg))/case
                out=advice.inspect(s.CLI,folder,TRUST,(folder/"manifest.sha256").read_text().strip())
                self.assertIs(out["admission"],False)
                codes={f["code"] for f in out["advice"]}
                self.assertEqual("NULL_CONSTRAINT" in codes,case=="rejected")
                self.assertIn("LOCK_BUDGET",codes)
                self.assertNotIn("ALTER TABLE",json.dumps(out))

    def test_signed_historical_findings(self):
        for major in (16,17,18):
            for mode,case,code in [
                ("native","partial","PARTIAL_COMMIT"),("native","drift","SCHEMA_DRIFT"),
                ("native","data_loss","RECOVERY_FAILED"),("native","inverse_error","RECOVERY_FAILED"),
                ("docker","index_loss","PLAN_SCAN")]:
                with self.subTest(major=major,case=case):
                    path = s.ROOT/"analysis-recordings"/(mode+str(major))/case
                    out=advice.inspect(s.CLI,path,s.ROOT/"keys/evidence-1.2.0.json",
                                       (path/"manifest.sha256").read_text().strip())
                    self.assertIn(code,{f["code"] for f in out["advice"]})

    def test_wrong_pin(self):
        with self.assertRaises(subprocess.CalledProcessError):
            advice.inspect(s.CLI,STORE/"docker16"/"accepted",TRUST,"a"*64)

    def test_partial_and_drift(self):
        record=dict(policy=dict(max_wait_ms=50,min_samples=10,max_post_p95_us=3000),
            metrics=dict(journal_summary={"failure_step":2,"committed":1},locks={"max_wait_us":0},
                         protected_rows_changed=1),migration_sqlstate="23502",
            analysis=dict(drift={"expected_match":False},plan={"index_to_seq":True}))
        codes=[f["code"] for f in advice.recommendations(record)]
        self.assertEqual(codes,["PARTIAL_COMMIT","NULL_CONSTRAINT","DATA_CONTRACT","SCHEMA_DRIFT","PLAN_SCAN"])


if __name__=="__main__":
    unittest.main(verbosity=2)
