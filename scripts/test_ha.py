"""Black-box controls for candidate selection and signed HA records."""
from copy import deepcopy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ha_review as ha

GOOD = dict(schema="pgchangeproof.ha-snapshot/1", source_system_id=12345678, candidate_system_id=12345678,
            source_timeline=2, replay_timeline=2, required_lsn="1/0", replay_lsn="1/0",
            in_recovery=True, source_fenced=True, replay_active=True)


class Candidate(unittest.TestCase):
    def invoke(self, value, status):
        data = json.dumps(value) if isinstance(value, dict) else value
        p = subprocess.run([ha.CLI, "ha-check", "--stdin"], input=data.encode(), capture_output=True, timeout=10)
        self.assertEqual(p.returncode, status)
        for secret in (b"12345678", b"PRIVATE"):
            self.assertNotIn(secret, p.stdout+p.stderr)
        if status == 3:
            self.assertEqual(p.stdout, b"")
            return
        result = json.loads(p.stdout)
        self.assertIs(result["admission"], False)
        self.assertIs(result["eligible"], status == 0)
        self.assertEqual(result["schema"], "pgchangeproof.ha-check/1")
        return result

    def test_equal_and_ahead(self):
        for pos in ("1/0", "ffffffff/FFFFFFFF"):
            self.assertEqual(self.invoke(dict(GOOD, replay_lsn=pos), 0)["remaining_bytes"], 0)

    def test_union_and_individual_blocks(self):
        cases = [("source_not_fenced", "source_fenced", False), ("different_cluster", "candidate_system_id", 9),
                 ("different_timeline", "source_timeline", 1), ("not_standby", "in_recovery", False),
                 ("replay_paused", "replay_active", False), ("behind_fence", "replay_lsn", "0/FFFFFFFF")]
        for reason, key, value in cases:
            self.assertEqual(self.invoke({**GOOD, key:value}, 1)["reasons"], [reason])
        both = self.invoke(dict(GOOD, **{k:v for _, k, v in cases}), 1)
        self.assertEqual(both["reasons"], [r for r, _, _ in cases])
        self.assertEqual(both["remaining_bytes"], 1)

    def test_bad_input(self):
        raw = json.dumps(GOOD)
        self.invoke(raw.ljust(4096), 0)
        for v in [raw.ljust(4097), raw+raw, '{"replay_active":true,'+raw[1:], {}, dict(GOOD, source_fenced=1),
                  dict(GOOD, PRIVATE=True), dict(GOOD, replay_lsn="PRIVATE"), dict(GOOD, source_system_id=None),
                  dict(GOOD, replay_timeline=0), dict(GOOD, required_lsn="0/0"), dict(GOOD, source_system_id=2**64)]:
            self.invoke(v, 3)


class Evidence(unittest.TestCase):
    def test_current_recovery_smoke(self):
        from recovery_review import review
        root = ha.ROOT/"smoke-210"
        data = review(store=root/"soak", drills=root/"drills", trust=root/"lab.pub", minutes=1, rounds=1)
        self.assertEqual(data, json.loads((root/"review.json").read_bytes()))
        self.assertFalse(data["daily_profile"] or data["admission"])

    def test_all_versions(self):
        report = ha.review()
        self.assertIs(report["admission"], False)
        self.assertEqual(sum(p["cutovers"] for r in report["results"] for p in r["profiles"]), 48)

    def test_tampering_and_wrong_authority(self):
        with tempfile.TemporaryDirectory() as root:
            store = shutil.copytree(ha.STORE, Path(root)/"events")
            with self.assertRaises(subprocess.CalledProcessError):
                ha.review(store, ha.ROOT/"keys/release-2.1.0.pub")
            with (store/"pg16.json").open("ab") as stream:
                stream.write(b" ")
            with self.assertRaises(subprocess.CalledProcessError):
                ha.review(store)

    def test_semantic_failures(self):
        original = json.loads((ha.STORE/"pg16.json").read_bytes())
        for path, value in [(["profile"],"fast"), (["pair"],True), (["postgres"],"16.99"),
                            (["restart_verified"],False), (["outage","gap_bytes"],0),
                            (["outage","unfenced_blocked"],False), (["outage","continued_writes"],4999),
                            (["cutovers",1,"timelines"],[1,2]), (["cutovers",0,"remaining_bytes"],False),
                            (["cutovers",0,"stop_to_commit_us"],1), (["cutovers",1,"duplicate_suppressed"],False),
                            (["cutovers",0,"rolled_back"],False), (["cutovers",0,"rows"],5000), (["extra"],1)]:
            data = deepcopy(original)
            obj = data["trials"][0]
            for k in path[:-1]:
                obj = obj[k]
            obj[path[-1]] = value
            with self.assertRaises(ValueError):
                ha.summarize(data, 16)


if __name__ == "__main__":
    unittest.main()
