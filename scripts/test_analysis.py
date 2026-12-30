"""Functional contracts for pinned report comparison and inverse rehearsals."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from matrix_120 import ROOT, PCP, STORE, call, cli, prepare, arguments
from test_gate import command


class AnalysisTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)
        self.plan=prepare(self.root)

    def test_risk_ceiling_and_plan_regression(self):
        args=arguments("docker","index_loss",self.plan)
        yes=cli(0,*args,"--require-rollback","--require-schema-match","--max-risk","65")
        self.assertTrue(yes["comparison"]["catalog_equal"])
        self.assertTrue(yes["comparison"]["baseline_shapes_equal"])
        self.assertTrue(yes["comparison"]["candidate_shapes_equal"])
        no=cli(1,*args,"--max-risk","64")
        self.assertFalse(no["allow"])
        for row in no["versions"]:
            self.assertEqual(row["analysis_findings"],["max_risk"])
            self.assertEqual(row["analysis"]["risk"]["score"],65)
            self.assertTrue(row["analysis"]["plan"]["index_to_seq"])
        self.assertEqual(call(PCP,*args,"--max-risk","101").returncode,2)

    def test_unknown_rollback_is_not_verified(self):
        args=arguments("docker","staged",self.plan)
        self.assertTrue(cli(0,*args,"--max-risk","49","--require-schema-match")["allow"])
        no=cli(3,*args,"--require-rollback")
        self.assertTrue(all("require_rollback" in r["analysis_findings"] for r in no["versions"]))

    def test_legacy_analysis_controls_fail_closed(self):
        args=command(self.plan)
        self.assertEqual(call(*args).returncode,0)
        for opts in (["--max-risk","100"],["--require-schema-match"],["--require-rollback"]):
            self.assertEqual(call(*args,*opts).returncode,3)

    def test_no_override_of_recorded_failure(self):
        args=arguments("docker","additive",self.plan)
        report=cli(1,*args,"--max-risk","100","--require-rollback")
        for row in report["versions"]:
            self.assertIn("protected_rows",row["original_findings"])
            self.assertEqual(row["analysis"]["rollback"]["state"],"verified")
        self.assertFalse(report["allow"])

    def test_digest_binds_inverse_contents(self):
        dest=self.root/"copy"
        shutil.copytree(ROOT/"examples/analysis",dest)
        args=arguments("docker","index_loss",self.plan)
        args[args.index("--plan")+1]=dest/"index_loss.json"
        self.assertEqual(call(PCP,*args).returncode,0)
        (dest/"recreate.sql").write_text("SELECT 1")
        self.assertEqual(call(PCP,*args).returncode,3)
        plan=json.loads((dest/"index_loss.json").read_bytes())
        for value in ([],["../absent.sql"],["noop.sql"]*17):
            plan["rollback"]=value
            (dest/"bad.json").write_text(json.dumps(plan))
            self.assertEqual(call(PCP,"check","--plan",dest/"bad.json").returncode,2)

    def test_schema_drift_and_inverse_failure_are_independent(self):
        for case,rule in [("drift","expected_schema"),("residual","inverse"),
                          ("inverse_error","inverse"),("data_loss","inverse")]:
            report=cli(1,*arguments("native",case,self.plan))
            for row in report["versions"]:
                self.assertEqual(row["original_findings"],[rule])
        for case,state in [("partial","partial_commit"),("rollback","transaction_restored")]:
            report=cli(1,*arguments("native",case,self.plan))
            self.assertTrue(all(r["analysis"]["rollback"]["state"]==state for r in report["versions"]))

    def test_redaction_and_archives(self):
        files=list(STORE.glob("*/*/evidence.pcpe"))
        self.assertEqual(len(files),39)
        for f in files:
            raw=f.read_bytes()
            for name in (b"lookup_balance",b"balance_audit",b"absent_field",b"SELECT ",b"postgres://"):
                self.assertNotIn(name,raw)
        changed=self.root/"bad.pcpe"
        changed.write_bytes(raw[:-1]+bytes([raw[-1]^1]))
        self.assertEqual(call(PCP,"inspect","--bundle",changed).returncode,3)


if __name__=="__main__":
    unittest.main(verbosity=2)
