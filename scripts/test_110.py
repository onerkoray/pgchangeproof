"""Release candidate controls, private path rejection and three-major admission."""
import io
import time
from promote import q
import os
import shutil
import json
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile
from test_gate import ROOT, PCP, call, prepare
from privacy import inspect_bytes
from preflight import sanitized
from promote import sha, _sign_payload
from types import SimpleNamespace
sys.path.insert(0,str(ROOT/"ci"))
from candidate import validate, VERSION, TARGETS


class Controls(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work=Path(tmp.name)

    def test_privacy_in_binary_and_nested_zip(self):
        home = "C:" + chr(92) + "Users" + chr(92) + "fixture"
        address = "fixture" + chr(64) + "example.invalid"
        for text in (home, address, "/"+"home"+"/fixture", "/"+"Users"+"/fixture"):
            self.assertNotIn(text,sanitized(text))
            raw=io.BytesIO()
            with zipfile.ZipFile(raw,"w") as z:
                z.writestr("binary",text.encode("utf-16le"))
            with self.assertRaises(ValueError):
                inspect_bytes("test.zip",raw.getvalue())
        with self.assertRaises(ValueError):
            inspect_bytes("local.key",b"temporary")

    def test_workflow_boundary(self):
        target=next(k for k,v in TARGETS.items() if v==sys.platform)
        ref="refs/tags/v"+VERSION
        validate(target,ref,"push")
        for args in [(target,ref+"-other","push"),(target,ref,"pull_request"),("other",ref,"push")]:
            with self.assertRaises(ValueError):
                validate(*args)
        wf=(ROOT/".github/workflows/release.yml").read_text()
        build,sign=wf.split("  provenance:\n")
        for name in TARGETS:
            self.assertIn(name,build)
        for token in ("id-token: write","attestations: write","github.ref_protected",
                      "environment: production","--source-digest","--deny-self-hosted-runners"):
            self.assertIn(token,sign)
            self.assertNotIn(token,build)
        self.assertNotIn("actions/checkout@",sign)
        self.assertNotIn("secrets.",wf)

    def test_offline_promotion_and_install(self):
        td=self.work
        private,pub=td/"private.key",td/"release.pub"
        self.assertEqual(call(PCP,"keygen","--secret",private,"--public",pub).returncode,0)
        folder=td/"unsigned"
        self.assertEqual(call(sys.executable,ROOT/"scripts/package_release.py","--binary",PCP,
                              "--out-dir",folder).returncode,0)
        package=td/"candidate.zip"
        def wrap():
            with zipfile.ZipFile(package,"w") as z:
                for f in folder.iterdir():
                    z.write(f,f.name)
            return sha(package.read_bytes())
        approved=wrap()
        dest=td/"signed"
        target=next(k for k,v in TARGETS.items() if v==sys.platform)
        # The low-level package writer is exercised separately from the approval CLI.
        approver = td/"approver.pub"
        self.assertEqual(call(PCP,"keygen","--secret",td/"review.key","--public",approver).returncode,0)
        authority = td/"authority.json"
        now = int(time.time())
        authority.write_bytes(q.canonical(dict(schema="pgchangeproof.authority/1", repository="example/project",
            version=VERSION, target=target, valid_from=now-60, expires=now+600, revoked=[],
            approver_sha256=sha(approver.read_bytes()), release_key_sha256=sha(pub.read_bytes()))))
        pin = sha(authority.read_bytes())
        def sign(digest,public=pub):
            return _sign_payload(SimpleNamespace(key=private,pubkey=public,candidate=package,
                                 target=target,verifier=PCP,out=dest,approved_sha256=digest,
                                 authority=authority,authority_sha256=pin,approver=approver,repository="example/project"),
                                 dict(scope="lab",daily=None,authority_sha256=pin,expires=now+600,
                                      decision_sha256="0"*64,qualification_sha256="1"*64))
        with self.assertRaises(ValueError):
            sign("0"*64)
        with self.assertRaises(ValueError):
            sign(approved,ROOT/"keys/demo-ci.pub")
        (folder/"unexpected").write_bytes(b"extra")
        with self.assertRaises(ValueError):
            sign(wrap())
        self.assertFalse(dest.exists())
        (folder/"unexpected").unlink()
        self.assertEqual(wrap(),approved)
        self.assertEqual(sign(approved)["approved_sha256"],approved)
        with self.assertRaises(ValueError):
            sign(approved)
        self.assertEqual(call(sys.executable,ROOT/"scripts/install.py","--from",dest,"--prefix",td/"bin",
                              "--version",VERSION,"--verifier",PCP,"--pubkey",pub).returncode,0)
        self.assertEqual((td/"bin"/PCP.name).read_bytes(),PCP.read_bytes())

    def test_three_signed_receipts(self):
        plan=prepare(self.work)
        cli=[sys.executable,"-I",ROOT/"ci/exchange.py"]
        private,pub=self.work/"ci.key",self.work/"ci.pub"
        self.assertEqual(call(PCP,"keygen","--secret",private,"--public",pub).returncode,0)
        env=dict(os.environ, GITHUB_SHA="1"*40,PCP_BASE="2"*40,GITHUB_RUN_ID="5",
                 GITHUB_RUN_ATTEMPT="1",GITHUB_REPOSITORY="local/fixture",
                 GITHUB_STEP_SUMMARY=str(self.work/"summary"),PCP_BIN=str(PCP),
                 PCP_REQUIRE_18="1",PCP_SIGN_KEY=str(private))
        received=self.work/"received"
        for pg in ("16","17","18"):
            dest=received/("pg"+pg)
            dest.mkdir(parents=True)
            for name in ("manifest.sha256","evidence.pcpe"):
                shutil.copyfile(ROOT/"validation"/("docker"+pg)/"safe"/name,dest/name)
            env["GITHUB_OUTPUT"]=str(self.work/pg)
            self.assertEqual(call(*cli,"seal",dest,pg,env=env).returncode,0)
            env["SEAL"+pg]=(self.work/pg).read_text().strip().split("=")[1]
        del env["PCP_SIGN_KEY"]
        env["PCP_SIGN_PUBKEY"]=str(pub)
        for name,opts,expected in [("valid",{},0),("wrong",{"SEAL18":env["SEAL16"]},3),
                                   ("mode",{"PCP_REQUIRE_18":"0"},3)]:
            out=self.work/name
            self.assertEqual(call(*cli,"admit",received,plan,out,env={**env,**opts}).returncode,expected)
            doc=json.loads((out/"decision.json").read_bytes())
            self.assertEqual(doc["allow"],expected==0)
            if expected==0:
                self.assertTrue(doc["signatures_verified"])
                self.assertEqual(len(doc["receipts"]),3)

    def test_pg18_required_and_signed(self):
        args=[PCP,"gate","--plan",prepare(self.work),"--policy",ROOT/"ci/policy.json",
              "--require-pg18","--pubkey",ROOT/"keys/evidence-1.1.0.json"]
        for pg in ("16","17","18"):
            folder=ROOT/"validation"/("docker"+pg)/"safe"
            if pg=="18":
                self.assertEqual(call(*args).returncode,2)
            args += ["--pg"+pg,folder/"evidence.pcpe","--pin"+pg,(folder/"manifest.sha256").read_text().strip()]
            if pg=="18":
                self.assertEqual(call(*args).returncode,3)
            args += ["--sig"+pg,folder/"evidence.sig"]
        result=call(*args)
        self.assertEqual(result.returncode,0)
        self.assertEqual(len(json.loads(result.stdout)["versions"]),3)
        for flag,replacement in [("--sig18",args[args.index("--sig16")+1]),("--pin18","0"*64),
                                 ("--pg18",args[args.index("--pg17")+1])]:
            changed=args.copy()
            changed[changed.index(flag)+1]=replacement
            self.assertEqual(call(*changed).returncode,3)


if __name__=="__main__":
    unittest.main(verbosity=2)
