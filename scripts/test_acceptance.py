"""Test daily acceptance arithmetic, criteria commitment, clock continuity and scanner boundaries."""
import copy
import gzip
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parent))
import daily_assess as daily
import campaign_match
import journal
from privacy import inspect_bytes, scan
from recovery_review import ROOT, collect
from release_info import VERSION

CANARY = ROOT/"canary-240"
CANARY_PIN = json.loads((ROOT/"docs/canary-240.pin.json").read_bytes())["key_sha256"]


class Criteria(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)
        self.raw = (ROOT/"ops/acceptance.json").read_bytes()

    def test_candidate_binding_is_diagnostic_only(self):
        report = dict(daily_profile=True, minutes=1440, criteria_sha256=journal.digest(self.raw),
                      accepted=True)
        a, b = "a" * 64, "b" * 64
        for current, passed, expected in [(a,True,True), (a,False,False), (b,True,False)]:
            result = campaign_match.compare(current, a, dict(report, accepted=passed))
            self.assertIs(result["matched_and_passed"], expected)
            self.assertIs(result["admission"], False)
        for invalid in [dict(minutes=10), dict(daily_profile=False), dict(criteria_sha256=b)]:
            with self.assertRaises(ValueError):
                campaign_match.compare(a, a, dict(report, **invalid))
        with self.assertRaises(ValueError):
            campaign_match.compare(None, None, report)

    def test_reject_candidate_before_unpacking(self):
        candidate = self.tmp / "wrong.zip"
        candidate.write_bytes(b"not a package")
        with self.assertRaises(ValueError):
            campaign_match.candidate_digest(candidate, "0" * 64)

    def test_canary_commits_to_the_published_limits(self):
        engine,committed = journal.recorded_engine(CANARY/"journal",10)
        self.assertEqual([engine,committed],[VERSION,journal.digest(self.raw)])
        self.assertEqual((CANARY/"acceptance.json").read_bytes(),self.raw)

    def test_short_run_is_never_a_day(self):
        with self.assertRaises((ValueError,OSError)):
            daily.assess(CANARY,CANARY_PIN)

    def test_measurements_follow_signed_samples(self):
        rows,_ = collect(CANARY/"soak",CANARY/"drills",CANARY/"lab.pub",daily.CLI,10,3)
        raw = json.loads((CANARY/"soak/pg17.json").read_bytes())
        observed = daily.measure(rows[1],raw)
        self.assertEqual(observed["max_unreconciled_rows"],0)
        self.assertEqual(observed["max_statement_us"],max(s["latency"]["max_us"] for s in raw["samples"]))
        self.assertEqual(observed["min_updates_per_minute"],min(sum(s["counts"]) for s in raw["samples"]))
        self.assertEqual(daily.decide(observed,observed),[])
        for name in observed:
            step = 1 if name.startswith("min_") else -1
            self.assertEqual(daily.decide(dict(observed,**{name:observed[name]+step}),observed),[name])

    def test_limits_reject_edits(self):
        doc = json.loads(self.raw)
        daily.criteria(self.raw,1440)
        for change in [dict(minutes=10),dict(schema="other"),dict(extra=1),dict(load={}),
                       dict(maintenance=dict(doc["maintenance"],min_checkpoints=True)),
                       dict(recovery_point=dict(max_unreconciled_rows=-1))]:
            with self.subTest(change=change),self.assertRaises(ValueError):
                daily.criteria(json.dumps(dict(doc,**change)).encode(),1440)
        with self.assertRaises(ValueError):
            daily.criteria(self.raw.replace(b'"minutes"',b'"minutes": 1440, "minutes"',1),1440)

    def test_changed_limits_break_the_commitment(self):
        run = shutil.copytree(CANARY,self.tmp/"run")
        doc = json.loads(self.raw)
        doc["load"]["max_statement_us"] = 1
        (run/"acceptance.json").write_text(json.dumps(doc))
        import campaign_export
        with self.assertRaises(ValueError):
            campaign_export.export(run,"canary",CANARY_PIN,self.tmp/"out.zip")
        result = campaign_export.export(CANARY,"canary",CANARY_PIN,self.tmp/"out.zip")
        self.assertFalse(result["admission"] or result["daily_profile"])


@unittest.skipUnless(sys.platform.startswith("linux"),"Campaign runner is Linux only")
class Clock(unittest.TestCase):
    def test_suspension_and_clock_steps(self):
        import run_resilience as runner
        self.assertTrue(runner.continuous((10.0,1000.0),(10.2,1002.0)))
        self.assertFalse(runner.continuous((10.0,1000.0),(12.0,1000.0)))
        for moved in (994.0,1006.0):
            self.assertFalse(runner.continuous((10.0,1000.0),(10.0,moved)))


class Scanner(unittest.TestCase):
    def test_account_and_home_paths(self):
        for text in [b"https://api.github.com/repositories/"+b"123456/releases",
                     b"https://api.github.com/"+b"user/9001/repos", b"at /root/"+b".cargo/registry"]:
            with self.subTest(text=text),self.assertRaises(ValueError):
                scan(text)
        for text in [b"https://api.github.com/repos/example/project",b"workspace/root/bin/tool",b"/root"]:
            scan(text)

    def archive(self, data, mode="w:gz", **owner):
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer,mode=mode) as tar:
            info = tarfile.TarInfo("notes.txt")
            info.size = len(data)
            for key,value in owner.items():
                setattr(info,key,value)
            tar.addfile(info,io.BytesIO(data))
        return buffer.getvalue()

    def test_nested_archives(self):
        leak = b"contact someone@"+b"mail.invalid"
        for mode in ("w","w:gz","w:xz","w:bz2"):
            inspect_bytes("bundle.tar",self.archive(b"clean",mode))
            with self.subTest(mode=mode),self.assertRaises(ValueError):
                inspect_bytes("bundle.tar",self.archive(leak,mode))
        for owner in (dict(uid=1000),dict(uname="builder"),dict(gname="staff")):
            with self.subTest(owner=owner),self.assertRaises(ValueError):
                inspect_bytes("bundle.tar",self.archive(b"clean",**owner))
        with self.assertRaises(ValueError):
            inspect_bytes("notes.gz",gzip.compress(leak))
        inspect_bytes("notes.gz",gzip.compress(b"clean"))


@unittest.skipUnless(sys.platform.startswith("linux"),"Helper targets Linux")
class Dependency(unittest.TestCase):
    def test_archive_location_is_explicit(self):
        env = {k:v for k,v in os.environ.items() if k != "TRUEUP_ARCHIVE_URL"}
        for value in (None,"http://example.invalid/a.tgz","file:///tmp/a.tgz"):
            with self.subTest(value=value):
                run = subprocess.run(["bash",ROOT/"scripts/get-trueup.sh"],capture_output=True,text=True,timeout=20,
                                     env=env if value is None else dict(env,TRUEUP_ARCHIVE_URL=value))
                self.assertNotEqual(run.returncode,0)
                self.assertIn("TRUEUP_ARCHIVE_URL",run.stderr)


if __name__ == "__main__":
    unittest.main()
