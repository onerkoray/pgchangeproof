"""Test suite for the static SQL and execution-plan risk linter (`pgchangeproof lint`)."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BIN = ROOT / ("target/release/pgchangeproof.exe" if os.name == "nt" else "target/release/pgchangeproof")
if not DEFAULT_BIN.is_file():
    DEFAULT_BIN = ROOT / ("bin/pgchangeproof.exe" if os.name == "nt" else "bin/pgchangeproof")
PCP = Path(os.environ.get("PCP_BIN", DEFAULT_BIN)).resolve()


def run_lint(*args):
    return subprocess.run([str(PCP), "lint", *[str(a) for a in args]], capture_output=True, text=True, timeout=30)


def make_temp_plan(tmp: Path, sql: str, mode: str = "transaction", samples: int = 200, min_samples: int = 150) -> Path:
    src = ROOT / "examples/ledger"
    dst = tmp / "plan_dir"
    shutil.copytree(src, dst)
    (dst / "step.sql").write_bytes(sql.encode("utf-8"))
    plan = json.loads((dst / "safe.json").read_text(encoding="utf-8"))
    plan["schema"] = "pgchangeproof.plan/1"
    plan["migration"] = ["step.sql"]
    plan["execution"] = {"modes": [mode], "statement_timeout_ms": 8000, "lock_timeout_ms": 3000}
    plan["samples"] = samples
    plan["policy"]["min_samples"] = min_samples
    p = dst / "lint_plan.json"
    p.write_bytes((json.dumps(plan, indent=2) + "\n").encode("utf-8"))
    return p


class LintTests(unittest.TestCase):
    def test_example_safe_has_no_errors_and_strict_flags_lock_warning(self):
        r = run_lint("--plan", ROOT / "examples/ledger/safe.json")
        self.assertEqual(r.returncode, 0, r.stderr)
        doc = json.loads(r.stdout)
        self.assertEqual(doc["schema"], "pgchangeproof.lint/1")
        self.assertEqual(doc["errors"], 0)
        rules = [f["rule"] for f in doc["findings"]]
        self.assertIn("exclusive_lock_ddl", rules)

        rs = run_lint("--plan", ROOT / "examples/ledger/safe.json", "--strict")
        self.assertEqual(rs.returncode, 1)

    def test_example_partial_warns_non_atomic_prefix(self):
        r = run_lint("--plan", ROOT / "examples/ledger/partial.json")
        self.assertEqual(r.returncode, 0, r.stderr)
        doc = json.loads(r.stdout)
        rules = [f["rule"] for f in doc["findings"]]
        self.assertIn("non_atomic_prefix", rules)

    def test_example_small_warns_insufficient_samples(self):
        r = run_lint("--plan", ROOT / "examples/load/small.json")
        self.assertEqual(r.returncode, 0, r.stderr)
        doc = json.loads(r.stdout)
        rules = [f["rule"] for f in doc["findings"]]
        self.assertIn("insufficient_planned_samples", rules)

    def test_concurrent_in_transaction_fails_without_leaking_sql(self):
        secret_ident = "pcp_secret_table_9f2a"
        sql = f"CREATE UNIQUE INDEX CONCURRENTLY idx_x ON public.{secret_ident} (id);"
        with tempfile.TemporaryDirectory() as td:
            p = make_temp_plan(Path(td), sql, mode="transaction")
            r = run_lint("--plan", p)
            self.assertEqual(r.returncode, 1)
            self.assertNotIn(secret_ident, r.stdout + r.stderr)
            doc = json.loads(r.stdout)
            self.assertEqual(doc["errors"], 1)
            self.assertEqual(doc["findings"][0]["rule"], "concurrent_in_transaction")

    def test_comments_and_string_literals_are_ignored(self):
        sql = (
            "SELECT 'DROP TABLE accounts', $tag$TRUNCATE orders;$tag$\n"
            "-- CREATE INDEX CONCURRENTLY ignored_idx ON public.a (id);\n"
            "/* nested /* VACUUM FULL; */ DROP TABLE accounts; */\n"
            ";\n"
        )
        with tempfile.TemporaryDirectory() as td:
            p = make_temp_plan(Path(td), sql, mode="transaction")
            r = run_lint("--plan", p)
            self.assertEqual(r.returncode, 0, r.stderr)
            doc = json.loads(r.stdout)
            self.assertEqual(doc["errors"], 0)
            self.assertEqual(doc["warnings"], 0)
            self.assertEqual(doc["findings"], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
