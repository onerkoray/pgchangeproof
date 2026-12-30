"""Exercise calibration boundaries, signatures, profile redaction and cost veto."""
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from matrix_130 import PCP, STORE, PLANS, TRUST, calibrate_args, inspect, gate_args, cli, call
from matrix_120 import arguments


class CalibrationTests(unittest.TestCase):
    def test_no_duplicate_receipts(self):
        args = calibrate_args("16", "control")
        args[-1] = args[-3]
        self.assertEqual(call(PCP, *args).returncode, 3)

    def test_minimum_repetitions(self):
        self.assertEqual(call(PCP, *calibrate_args("17", "control")[:-6]).returncode, 2)

    def test_mixed_version_or_plan(self):
        for other in [("17", "delay"), ("16", "control")]:
            args = calibrate_args("16", "delay")
            args[-1] = calibrate_args(*other)[-1]
            self.assertEqual(call(PCP, *args).returncode, 3)

    def test_mixed_runtime(self):
        args = calibrate_args("18", "index_loss")
        args[-1] = STORE / "docker18/index_loss"
        self.assertEqual(call(PCP, *args).returncode, 3)

    def test_wrong_signer_and_pin(self):
        args = calibrate_args("18", "control")
        args[args.index(TRUST)] = TRUST.parent / "release-1.3.0.pub"
        self.assertEqual(call(PCP, *args).returncode, 3)
        with tempfile.TemporaryDirectory() as folder:
            args = calibrate_args("18", "control")
            dest = Path(folder) / "copy"
            shutil.copytree(args[-1], dest)
            args[-1] = dest
            (dest / "manifest.sha256").write_text("0" * 64)
            self.assertEqual(call(PCP, *args).returncode, 3)

    def test_larger_tolerance_cannot_override_failed_policy(self):
        d = cli(1, *calibrate_args("16", "delay"), "--floor-us", "1000000")
        self.assertEqual(d["probes"]["orders"]["state"], "within_tolerance")
        self.assertIn("fail", d["recorded_verdicts"])
        self.assertTrue(d["diagnostic_only"])

    def test_profile_slots_and_redaction(self):
        p = inspect(STORE / "native17/index_loss-1")["analysis"]["profiles"]
        self.assertEqual([r["slot"] for r in p], [0, 1, 2] * 4)
        for label in ("orders_by_account", "account_id", "pg_sleep", "probe_config", "Index Cond"):
            self.assertNotIn(label, json.dumps(p))
        recent = [r for r in p if r["probe"] == "recent" and r["slot"] > 0]
        self.assertEqual(len(recent), 2)
        for r in recent:
            self.assertEqual((r["before"]["sort_nodes"], r["after"]["sort_nodes"]), (1, 0))
            self.assertGreater(r["cost_ratio_bps"], 30000)
            self.assertIn("Materialize", [n["kind"] for n in r["after"]["shape"]["nodes"]])
        self.assertTrue(all(r["cost_ratio_bps"] == 10000 for r in p if r["probe"] == "primary"))

    def test_invalid_parameter_selection(self):
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder) / "plans"
            shutil.copytree(PLANS, dest)
            path = dest / "control.json"
            config = json.loads(path.read_bytes())
            for keys in [[0], [1001], [1, 1], [1, 2, 3, 4], [7, 6]]:
                config["workload"]["profile_keys"] = keys
                path.write_text(json.dumps(config))
                self.assertEqual(call(PCP, "check", "--plan", path).returncode, 2)

    def test_legacy_cannot_pass_optional_ceiling(self):
        d = cli(3, *arguments("docker", "index_loss", None), "--max-profile-cost-bps", "1000000")
        self.assertFalse(d["allow"])

    def test_exact_cost_boundary(self):
        gate = gate_args()
        rows = cli(0, *gate)["versions"]
        ceiling = max(p["cost_ratio_bps"] for r in rows for p in r["analysis"]["profiles"])
        self.assertTrue(cli(0, *gate, "--max-profile-cost-bps", str(ceiling))["allow"])
        self.assertFalse(cli(1, *gate, "--max-profile-cost-bps", str(ceiling-1))["allow"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
