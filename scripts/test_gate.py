"""Re-run the dual-major gate and local GitHub handoff against the twelve M4 records."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
PCP = Path(os.environ.get("PCP_BIN", ROOT/"bin/pgchangeproof")).resolve()
STORE = ROOT/"ci-recordings"
POLICY = ROOT/"ci/policy.json"
CI = ROOT/"ci"
VERSIONS = ("16", "17")


def call(*args, env=None):
    return subprocess.run(args, env=env, capture_output=True, timeout=40)


def prepare(folder):
    candidate = folder / "candidate"
    (candidate/"changes").mkdir(parents=True)
    for index, name in enumerate(["backfill.sql", "require.sql"], 1):
        shutil.copy(ROOT/"examples/ledger"/name, candidate/"changes"/f"{index:03d}_{name}")
    # These files must have no influence over the reviewed staging process.
    (candidate/"ci").mkdir()
    (candidate/"ci/policy.json").write_text("invalid")
    (candidate/"examples").mkdir()
    (candidate/"examples/fixture.sql").write_text("invalid")
    plan = folder/"staged/plan.json"
    result = call(sys.executable, "-I", CI/"stage.py", candidate, plan.parent)
    if result.returncode:
        raise RuntimeError("staging failed")
    return plan


def command(plan, runtime="docker", case="safe", policy=POLICY):
    args = [PCP, "gate", "--plan", plan, "--policy", policy]
    for pg in VERSIONS:
        record = STORE / (runtime+pg) / case
        args += ["--pg"+pg, record/"evidence.pcpe", "--pin"+pg, (record/"manifest.sha256").read_text().strip()]
    if runtime == "native":
        args += ["--native-lab"]
    return args


class Gate(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)
        self.plan = prepare(self.tmp)

    def test_matrix(self):
        for runtime in ["docker", "native"]:
            for case, plan, policy, expected in [
                    ("safe", self.plan, POLICY, "pass"),
                    ("partial", ROOT/"examples/ledger/partial.json", POLICY, "fail"),
                    ("small", ROOT/"examples/load/small.json", CI/"workload-policy.json", "inconclusive")]:
                with self.subTest(runtime=runtime, case=case):
                    result = call(*command(plan, runtime, case, policy))
                    self.assertEqual(result.returncode, 1 if case == "partial" else
                                     0 if case == "safe" and runtime == "docker" else 3)
                    doc = json.loads(result.stdout)
                    self.assertEqual(doc["verdict"], expected)
                    self.assertEqual(doc["allow"], result.returncode == 0)
                    self.assertEqual([v["postgres"] for v in doc["versions"]], ["16.16", "17.12"])
                    for row in doc["versions"]:
                        self.assertEqual(row["original"], expected)
                        if case == "small":
                            self.assertEqual(row["reviewed"], "pass")

    def test_single_major_veto(self):
        result = call(*command(self.plan, policy=CI/"split-policy.json"))
        doc = json.loads(result.stdout)
        self.assertEqual(result.returncode, 1)
        self.assertFalse(doc["allow"])
        self.assertEqual([x["effective"] for x in doc["versions"]], ["pass","fail"])

    def test_stricter_base_policy(self):
        for key, value, code in [("min_samples", 201, 3), ("max_post_p95_us", 1, 1)]:
            p = self.tmp / "strict.json"
            p.write_text(json.dumps({**json.loads(POLICY.read_text()), key:value}))
            r = call(*command(self.plan, policy=p))
            self.assertEqual(r.returncode, code)
            self.assertFalse(json.loads(r.stdout)["allow"])

    def test_fail_closed(self):
        bad = self.tmp/"changed.pcpe"
        bad.write_bytes((STORE/"docker17/safe/evidence.pcpe").read_bytes()+b'!')
        for flag, value in [("--pin16", "0"*64), ("--pg17", bad), ("--pg16", self.tmp/"missing"),
                            ("--pg17", STORE/"docker16/safe/evidence.pcpe"),
                            ("--plan", ROOT/"examples/ledger/safe.json")]:
            args = command(self.plan)
            args[args.index(flag)+1] = value
            r = call(*args)
            self.assertEqual((r.returncode, r.stdout), (3, b""))
        for args in [command(self.plan, "native")[:-1], command(self.plan)+["--native-lab"]]:
            self.assertEqual(call(*args).returncode, 3)
        self.assertEqual(call(*command(self.plan)[:-4]).returncode, 2)
        self.assertEqual(call(*command(self.plan, policy=CI/"workload-policy.json")).returncode, 2)
        with (self.plan.parent/"001_backfill.sql").open("a") as f:
            f.write("\n")
        self.assertEqual(call(*command(self.plan)).returncode, 3)

    def test_reject_invalid_entries(self):
        cand = self.tmp/"candidate"
        steps = cand/"changes"
        def blocked():
            self.assertNotEqual(call(sys.executable, "-I", CI/"stage.py", cand, self.tmp/"other").returncode, 0)
            shutil.rmtree(self.tmp/"other", ignore_errors=True)
        for name in ["004_gap.sql", "003_invalid.txt", "002_repeat.sql"]:
            (steps/name).write_text("SELECT 1")
            blocked()
            (steps/name).unlink()
        link = steps/"003_link.sql"
        try:
            link.symlink_to(POLICY)
        except OSError as exc:
            if os.name != "nt" or getattr(exc, "winerror", None) != 1314:
                raise
        else:
            blocked()
            link.unlink()
        link.write_bytes(b"x"*1048577)
        blocked()
        link.unlink()
        shutil.rmtree(steps)
        steps.mkdir()
        blocked()
        steps.rmdir()
        try:
            steps.symlink_to(ROOT/"changes")
        except OSError as exc:
            if os.name != "nt" or getattr(exc, "winerror", None) != 1314:
                raise
        else:
            blocked()

    def test_artifact_binding(self):
        env = dict(os.environ, GITHUB_SHA="1"*40, PCP_BASE="2"*40, GITHUB_RUN_ID="42",
                   GITHUB_RUN_ATTEMPT="1", GITHUB_REPOSITORY="local/fixture",
                   GITHUB_STEP_SUMMARY=str(self.tmp/"summary"), PCP_BIN=str(PCP))
        directory = self.tmp/"received"
        base = [sys.executable, "-I", CI/"exchange.py"]
        for pg in VERSIONS:
            folder = directory/("pg"+pg)
            shutil.copytree(STORE/("docker"+pg)/"safe", folder)
            out = self.tmp/pg
            env["GITHUB_OUTPUT"] = str(out)
            self.assertEqual(call(*base, "seal", folder, pg, env=env).returncode, 0)
            env["SEAL"+pg] = out.read_text().strip().split("=")[1]
            self.assertEqual(env["SEAL"+pg], hashlib.sha256((folder/"receipt.json").read_bytes()).hexdigest())
        def admit(code, **overrides):
            dest = self.tmp/"decision"
            result = call(*base, "admit", directory, self.plan, dest, env={**env, **overrides})
            self.assertEqual(result.returncode, code)
            self.assertEqual(json.loads((dest/"decision.json").read_text())["allow"], code == 0)
            self.assertIn("ALLOW" if not code else "BLOCK", (dest/"summary.md").read_text())
            shutil.rmtree(dest)
        admit(0)
        for key, value in [("GITHUB_SHA","3"*40), ("PCP_BASE","4"*40), ("GITHUB_RUN_ID","43"),
                           ("GITHUB_RUN_ATTEMPT","2"), ("SEAL16",""), ("SEAL17",env["SEAL16"]),
                           ("GITHUB_REPOSITORY","different/repository")]:
            admit(3, **{key:value})
        pg = directory/"pg16"
        extra = pg/"foreign.txt"
        extra.touch()
        admit(3)
        extra.unlink()
        with (pg/"evidence.pcpe").open("ab") as f:
            f.write(b"changed")
        admit(3)
        shutil.rmtree(pg)
        admit(3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
