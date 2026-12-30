"""Exercise the release boundary with real signed evidence and disposable identities."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile
from test_gate import ROOT, PCP, call
from matrix_240 import MAJORS, STORE, TRUST, gate, stage
import promote as sign
from promote import q
from candidate import package

CLI = [sys.executable,"-I",ROOT/"ci/exchange.py"]
ORIGIN = q.identity("example/project","1"*40,"51","2")


def pair(root, label):
    key = root/(label+".key")
    pub = key.with_suffix(".pub")
    subprocess.run([PCP,"keygen","--secret",key,"--public",pub,"--label",label],
                   check=True,capture_output=True)
    return key, pub


def copy_group(dest, case="accepted"):
    for pg in MAJORS:
        source = STORE/("docker"+pg)/case
        folder = dest/("pg"+pg)
        folder.mkdir(parents=True)
        for name in ("manifest.sha256","evidence.pcpe"):
            shutil.copyfile(source/name,folder/name)


class Handoff(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.t = Path(temp.name)
        self.plan = stage(self.t/"plan","accepted")
        self.received = self.t/"received"
        copy_group(self.received)
        self.env = dict(os.environ, GITHUB_SHA="1"*40, PCP_BASE="2"*40,
                        GITHUB_REPOSITORY="example/project", GITHUB_RUN_ATTEMPT="2",
                        GITHUB_RUN_ID="51", GITHUB_STEP_SUMMARY=str(self.t/"summary"),
                        PCP_BIN=str(PCP), PCP_REQUIRE_CURRENT="1", PCP_REQUIRE_18="1",
                        PCP_MAX_RISK="49", PCP_REQUIRE_SCHEMA_MATCH="1", PCP_REQUIRE_SIGNATURES="1")

    def deliver(self, mixed=False):
        key, pub = pair(self.t,"producer")
        other, second = pair(self.t,"alternate")
        trust = self.t/"trust.json"
        self.assertEqual(call(PCP,"keyring","--out",trust,"--add",pub,"--add",second).returncode,0)
        self.env["PCP_SIGN_PUBKEY"] = str(trust)
        for pg in MAJORS:
            output = self.t/pg
            env = dict(self.env,PCP_SIGN_KEY=str(other if mixed and pg=="18" else key),GITHUB_OUTPUT=str(output))
            p = call(*CLI,"seal",self.received/("pg"+pg),pg,env=env)
            self.assertEqual(p.returncode,0,p.stderr)
            self.env["SEAL"+pg] = output.read_text().strip().split("=")[1]

    def admit(self, expected, **kwargs):
        with tempfile.TemporaryDirectory() as work:
            out = Path(work)/"decision"
            outputs = Path(work)/"output"
            env = {**self.env,"GITHUB_OUTPUT":str(outputs),**kwargs}
            res = call(*CLI,"admit",self.received,self.plan,out,env=env)
            self.assertEqual(res.returncode,expected,res.stderr)
            raw = (out/"decision.json").read_bytes()
            decision = json.loads(raw)
            self.assertEqual(decision["allow"],expected==0)
            self.assertIn("decision_sha256="+q.sha(raw),outputs.read_text())
            if expected==0:
                self.assertTrue(decision["receipt_signatures_verified"] and decision["signatures_verified"])

    def test_three_signed_receipts_and_outputs(self):
        self.deliver()
        self.admit(0)
        self.admit(3,PCP_MAX_RISK="50")
        self.admit(3,PCP_REQUIRE_CURRENT="0")
        self.admit(3,PCP_SIGN_PUBKEY="")

    def test_mixed_active_keys_rejected(self):
        self.deliver(mixed=True)
        self.admit(3)

    def test_missing_producer_key(self):
        p = call(*CLI,"seal",self.received/"pg16","16",env=dict(self.env,PCP_SIGN_KEY=""))
        self.assertEqual(p.returncode,3)

    def test_changed_context_with_recomputed_outer_seal(self):
        self.deliver()
        self.env["GITHUB_RUN_ATTEMPT"]="3"
        for pg in MAJORS:
            p = self.received/("pg"+pg)/"receipt.json"
            row = json.loads(p.read_bytes())
            row["attempt"]="3"
            p.write_bytes((json.dumps(row,sort_keys=True,indent=2)+"\n").encode())
            self.env["SEAL"+pg]=q.sha(p.read_bytes())
        self.admit(3)

    def test_crossed_receipt_signatures(self):
        self.deliver()
        shutil.copyfile(self.received/"pg16/receipt.sig",self.received/"pg18/receipt.sig")
        self.admit(3)

    def test_engine_version_pin_and_complete_group(self):
        args = gate(self.plan,"accepted")
        self.assertEqual(call(PCP,*args).returncode,0)
        args[args.index(TRUST)] = ROOT/"keys/evidence-1.2.0.json"
        for pg in MAJORS:
            folder = ROOT/"analysis-recordings"/("docker"+pg)/"staged"
            args[args.index("--pg"+pg)+1] = folder/"evidence.pcpe"
            args[args.index("--pin"+pg)+1] = (folder/"manifest.sha256").read_text().strip()
            args[args.index("--sig"+pg)+1] = folder/"evidence.sig"
        self.assertEqual(call(PCP,*args).returncode,3)
        args.remove("--require-current-engine")
        self.assertEqual(call(PCP,*args).returncode,0)


@unittest.skipUnless(sys.platform=="linux","Release qualification runs on Linux")
class Qualification(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        root = Path(tmp.name)
        cls.received = root/"received"
        copy_group(cls.received)
        cls.candidates = root/"candidates"
        cls.candidates.mkdir()
        cls.target = q.TARGETS[0]
        out = cls.candidates/("candidate-"+cls.target+"-2")
        cls.candidate = package(cls.target,PCP,out)
        cls.bundle = root/"qualification.zip"
        q.build(cls.received,cls.candidates,ORIGIN,PCP,cls.bundle,lab=True)
        cls.reviewer, cls.approver = pair(root,"review")
        cls.signer, cls.pub = pair(root,"release")

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.t = Path(temp.name)
        self.a = argparse.Namespace(repository=ORIGIN["repository"],commit=ORIGIN["commit"],
            run="51",attempt="2",verifier=PCP,qualification=self.bundle,
            qualification_sha256=q.sha(self.bundle.read_bytes()),candidate=self.candidate,
            approved_sha256=q.sha(self.candidate.read_bytes()),target=self.target,
            approver=self.approver,pubkey=self.pub,key=self.reviewer,approval=self.t/"approval",out=self.t/"out")

        now = int(sign.time.time())
        self.a.authority = self.t/"authority.json"
        self.policy = dict(schema="pgchangeproof.authority/1", repository=self.a.repository,
            version=q.VERSION,target=self.target,valid_from=now-60,expires=now+3600,
            approver_sha256=q.sha(self.approver.read_bytes()),release_key_sha256=q.sha(self.pub.read_bytes()),
            revoked=[])
        self.pin_policy()

    def pin_policy(self):
        self.a.authority.write_bytes(q.canonical(self.policy))
        self.a.authority_sha256 = q.sha(self.a.authority.read_bytes())

    def test_prepare_authority_cli(self):
        self.a.authority = self.t/"new.json"
        command = [sys.executable,"-I",ROOT/"scripts/promote.py","prepare-authority",
            "--authority",self.a.authority,"--repository",self.a.repository,"--target",self.target,
            "--approver",self.approver,"--pubkey",self.pub]
        self.assertNotEqual(call(*command,"--hours","745").returncode,0)
        self.assertNotEqual(call(*command,"--revoke",sign.trust(self.pub)[0]).returncode,0)
        self.assertFalse(self.a.authority.exists())
        result = call(*command,"--hours","8")
        self.assertEqual(result.returncode,0)
        self.a.authority_sha256 = json.loads(result.stdout)["authority_sha256"]
        self.assertEqual(sign.authority(self.a,int(sign.time.time()))[0],self.a.authority_sha256)
        self.assertNotEqual(call(*command).returncode,0)

    def test_authority_expires_at_boundary(self):
        now = self.policy["expires"]
        sign.authority(self.a, now-1)
        with self.assertRaises(ValueError):
            sign.authority(self.a, now)

    def test_authority_rejects_both_revocations_and_scope_changes(self):
        original = self.policy.copy()
        for key,value in [("revoked",[sign.trust(self.approver)[0]]),("revoked",[sign.trust(self.pub)[0]]),
                          ("repository","other/project"),("version","1.0.0"),("target","other"),
                          ("approver_sha256","f"*64),("release_key_sha256","0"*64),
                          ("expires",original["valid_from"]+32*86400)]:
            self.policy = dict(original, **{key:value})
            self.pin_policy()
            with self.subTest(field=key), self.assertRaises(ValueError):
                sign.authority(self.a,int(sign.time.time()))

    def test_policy_rotation_requires_new_approval(self):
        self.approve()
        self.policy["expires"] -= 2
        self.pin_policy()
        with self.assertRaises(ValueError):
            sign._promote(self.a, lab=True)
        self.assertFalse(self.a.out.exists())

    def test_unpinned_or_noncanonical_policy(self):
        self.a.authority_sha256 = "a"*64
        with self.assertRaises(ValueError):
            sign.authority(self.a,int(sign.time.time()))
        self.a.authority.write_bytes(json.dumps(self.policy).encode())
        self.a.authority_sha256 = q.sha(self.a.authority.read_bytes())
        with self.assertRaises(ValueError):
            sign.authority(self.a,int(sign.time.time()))

    def approve(self):
        sign._approve(self.a,lab=True)
        self.a.key = self.signer

    def test_offline_promotion_and_install(self):
        self.approve()
        sign._promote(self.a,lab=True)
        self.assertEqual(call(sys.executable,"-I",ROOT/"scripts/install.py","--from",self.a.out,
            "--prefix",self.t/"bin","--version",q.VERSION,"--verifier",PCP,"--pubkey",self.pub).returncode,0)
        provenance = json.loads((self.a.out/"release-manifest.json").read_bytes())["promotion"]
        self.assertEqual(provenance["authority_sha256"], self.a.authority_sha256)
        self.assertEqual(provenance["approval_sha256"],q.sha((self.a.approval/"approval.json").read_bytes()))
        self.assertEqual((self.t/"bin"/PCP.name).read_bytes(),PCP.read_bytes())
        with self.assertRaises(ValueError):
            sign._promote(self.a,lab=True)

    def test_production_rejects_lab_and_unsigned_legacy_cli(self):
        with self.assertRaises(ValueError):
            sign._approve(self.a)
        self.assertEqual(call(sys.executable,"-I",ROOT/"scripts/promote.py",
                              "--approved-sha256",self.a.approved_sha256).returncode,2)

    def test_attestation_boundary_with_synthetic_other_targets(self):
        # Only the Linux payload is promoted. No native build claim for other platforms.
        candidates = self.t/"targets"
        shutil.copytree(self.candidates, candidates)
        for target in q.TARGETS[1:]:
            folder = candidates/f"candidate-{target}-2"
            folder.mkdir()
            with zipfile.ZipFile(folder/f"pgchangeproof-v{q.VERSION}-{target}.zip", "w") as z:
                z.writestr("test-target", target)
        self.a.qualification = self.t/"production-contract.zip"
        original_stage = q.stage
        def stage_fixture(_, path):
            original_stage(ROOT/"examples/qualification/accepted", path)
        with patch.object(q,"stage",stage_fixture):
            q.build(self.received,candidates,ORIGIN,PCP,self.a.qualification)
            self.a.qualification_sha256 = q.sha(self.a.qualification.read_bytes())
            with self.assertRaises(ValueError):
                sign._approve(self.a)
            self.a.daily_run=ROOT/"smoke-230"
            self.a.daily_key_sha256=q.sha((self.a.daily_run/"lab.pub").read_bytes())
            with self.assertRaises(ValueError):
                sign._approve(self.a)
            self.assertFalse(self.a.approval.exists())
        # Isolate GitHub attestation behavior from the independent daily evidence check.
        with patch.object(q,"stage",stage_fixture), patch.object(sign,"daily_binding",return_value={"fixture":True}):
            with patch.object(sign,"check_gh",side_effect=[None,subprocess.CalledProcessError(1,"gh")]):
                with self.assertRaises(subprocess.CalledProcessError):
                    sign._approve(self.a)
            self.assertFalse(self.a.approval.exists())
            with patch.object(sign,"check_gh") as attested:
                sign._approve(self.a)
                self.assertEqual([c.args[0].name for c in attested.call_args_list],
                                 ["candidate.zip","qualification.zip"])
            self.a.key = self.signer
            sign._promote(self.a)
            self.assertTrue((self.a.out/"release-manifest.json.sig").is_file())

    def test_required_gh_identity_and_failure(self):
        with patch("subprocess.run",side_effect=subprocess.CalledProcessError(1,"gh")) as runner:
            with self.assertRaises(subprocess.CalledProcessError):
                sign.check_gh(self.bundle,ORIGIN)
        args = runner.call_args.args[0]
        for item in ("--deny-self-hosted-runners",ORIGIN["commit"],ORIGIN["ref"],
                     ORIGIN["repository"]+"/"+ORIGIN["workflow"]):
            self.assertIn(item,args)

    def test_production_requires_native_matrix(self):
        with self.assertRaises(ValueError):
            q.build(self.received,self.candidates,ORIGIN,PCP,self.t/"bad.zip")
        self.assertFalse((self.t/"bad.zip").exists())

    def test_known_failure_cannot_be_qualified(self):
        bad = self.t/"bad"
        copy_group(bad,"rejected")
        with self.assertRaises(subprocess.CalledProcessError):
            q.build(bad,self.candidates,ORIGIN,PCP,self.t/"denied.zip",lab=True)

    def test_forged_decision_recomputed(self):
        path = self.t/"changed.zip"
        with zipfile.ZipFile(self.bundle) as z, zipfile.ZipFile(path,"w") as dest:
            for n in z.namelist():
                dest.writestr(n,b"{}" if n=="decision.json" else z.read(n))
        with self.assertRaises(ValueError):
            q.verify(path.read_bytes(),ORIGIN,PCP,lab=True)

    def test_separate_roles_and_lab_key_exclusion(self):
        for pub in (self.approver, TRUST.with_suffix(".pub")):
            self.a.pubkey = pub
            with self.assertRaises(ValueError):
                sign._approve(self.a,lab=True)
        self.assertFalse(self.a.approval.exists())

    def test_expiry_and_clock_skew(self):
        self.approve()
        issued = json.loads((self.a.approval/"approval.json").read_bytes())["issued"]
        for now in (issued-1,issued+86400):
            with patch("time.time",return_value=now), self.assertRaises(ValueError):
                sign._promote(self.a,lab=True)
        self.assertFalse(self.a.out.exists())

    def test_approval_binds_run_commit_target_and_hashes(self):
        self.approve()
        for field,value in (("run","52"),("attempt","3"),("commit","4"*40),("repository","other/project"),
                            ("target",q.TARGETS[1]),("qualification_sha256","0"*64),("approved_sha256","0"*64)):
            args = argparse.Namespace(**{**vars(self.a),field:value})
            with self.assertRaises((KeyError,ValueError)):
                sign._promote(args,lab=True)
        self.assertFalse(self.a.out.exists())

    def test_changed_approval_and_wrong_release_secret(self):
        self.approve()
        self.a.key = self.reviewer
        with self.assertRaises((ValueError,subprocess.CalledProcessError)):
            sign._promote(self.a,lab=True)
        self.a.key = self.signer
        (self.a.approval/"approval.json").write_bytes(b"{}")
        with self.assertRaises(subprocess.CalledProcessError):
            sign._promote(self.a,lab=True)
        self.assertFalse(self.a.out.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
