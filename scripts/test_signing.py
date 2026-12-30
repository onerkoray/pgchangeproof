"""Ed25519 signing, tamper rejection, cross-domain isolation, and signed CI handoff tests."""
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
DEFAULT_BIN = ROOT / ("target/release/pgchangeproof.exe" if os.name == "nt" else "target/release/pgchangeproof")
if not DEFAULT_BIN.is_file():
    DEFAULT_BIN = ROOT / ("bin/pgchangeproof.exe" if os.name == "nt" else "bin/pgchangeproof")
PCP = Path(os.environ.get("PCP_BIN", DEFAULT_BIN)).resolve()
STORE = ROOT / "ci-recordings"
SIG_STORE = STORE / "signatures"
DEMO_PUB = ROOT / "keys/demo-ci.pub"
POLICY = ROOT / "ci/policy.json"
CI = ROOT / "ci"


def call(*args, env=None):
    return subprocess.run([str(a) for a in args], env=env, capture_output=True, timeout=40)


def stage_default(folder: Path) -> Path:
    candidate = folder / "candidate"
    (candidate / "changes").mkdir(parents=True)
    for idx, name in enumerate(["backfill.sql", "require.sql"], 1):
        shutil.copyfile(ROOT / "examples/ledger" / name, candidate / "changes" / f"{idx:03d}_{name}")
    plan = folder / "staged/plan.json"
    res = call(sys.executable, "-I", CI / "stage.py", candidate, plan.parent)
    if res.returncode != 0:
        raise RuntimeError(res.stderr.decode("utf-8", errors="replace"))
    return plan


class SigningTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.tmp = Path(td.name)
        self.plan = stage_default(self.tmp)

    def make_keypair(self, name="test"):
        sec = self.tmp / f"{name}.key"
        pub = self.tmp / f"{name}.pub"
        r = call(PCP, "keygen", "--secret", sec, "--public", pub, "--label", f"lab-{name}")
        self.assertEqual(r.returncode, 0, r.stderr.decode())
        doc = json.loads(r.stdout)
        self.assertEqual(doc["schema"], "pgchangeproof.keygen/1")
        self.assertEqual(doc["algorithm"], "ed25519")
        return sec, pub, doc["key_id"]

    def test_keygen_refuses_overwrite(self):
        sec, pub, _ = self.make_keypair("dup")
        r = call(PCP, "keygen", "--secret", sec, "--public", self.tmp / "other.pub", "--label", "dup")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(r.stdout, b"")

    def test_sign_and_verify_file_roundtrip(self):
        sec, pub, kid = self.make_keypair("file")
        payload = self.tmp / "SHA256SUMS"
        payload.write_bytes(b"deadbeef  artifact.zip\n")
        sig = self.tmp / "SHA256SUMS.sig"
        r = call(PCP, "sign", "--key", sec, "--file", payload, "--out", sig)
        self.assertEqual(r.returncode, 0, r.stderr.decode())
        sdoc = json.loads(r.stdout)
        self.assertEqual(sdoc["subject"], "artifact")
        self.assertEqual(sdoc["key_id"], kid)

        vr = call(PCP, "verify-file", "--file", payload, "--sig", sig, "--pubkey", pub)
        self.assertEqual(vr.returncode, 0, vr.stderr.decode())
        self.assertEqual(json.loads(vr.stdout)["integrity"], "valid")

        # Tampered file rejected
        payload.write_bytes(b"deadbeef  artifact.zip!\n")
        self.assertEqual(call(PCP, "verify-file", "--file", payload, "--sig", sig, "--pubkey", pub).returncode, 3)

        # Wrong public key rejected
        payload.write_bytes(b"deadbeef  artifact.zip\n")
        _, other_pub, _ = self.make_keypair("wrong")
        self.assertEqual(call(PCP, "verify-file", "--file", payload, "--sig", sig, "--pubkey", other_pub).returncode, 3)

        # Renamed file rejected (filename bound into message)
        renamed = self.tmp / "OTHER_NAME"
        renamed.write_bytes(b"deadbeef  artifact.zip\n")
        self.assertEqual(call(PCP, "verify-file", "--file", renamed, "--sig", sig, "--pubkey", pub).returncode, 3)

    def test_all_12_demo_signatures_verify_and_audit(self):
        if not DEMO_PUB.is_file():
            self.skipTest("demo-ci.pub not generated yet")
        checked = 0
        for rt in ("docker", "native"):
            for pg in ("16", "17"):
                for case, plan in [
                    ("safe", self.plan),
                    ("partial", ROOT / "examples/ledger/partial.json"),
                    ("small", ROOT / "examples/load/small.json"),
                ]:
                    rec = STORE / f"{rt}{pg}" / case
                    arc = rec / "evidence.pcpe"
                    pin = (rec / "manifest.sha256").read_text().strip()
                    sig = SIG_STORE / f"{rt}{pg}" / case / "evidence.sig"
                    vr = call(PCP, "verify", "--bundle", arc, "--sha256", pin, "--sig", sig, "--pubkey", DEMO_PUB)
                    self.assertEqual(vr.returncode, 0, f"{rt}{pg}/{case}: {vr.stderr.decode()}")
                    vdoc = json.loads(vr.stdout)
                    self.assertTrue(vdoc["signature_verified"])
                    args = [PCP, "audit", "--plan", plan, "--bundle", arc, "--sha256", pin, "--pg", pg,
                            "--sig", sig, "--pubkey", DEMO_PUB]
                    if rt == "docker":
                        args.append("--require-docker")
                    ar = call(*args)
                    expected_rc = {"safe": 0, "partial": 1, "small": 3}[case]
                    self.assertEqual(ar.returncode, expected_rc)
                    self.assertTrue(json.loads(ar.stdout)["signature_verified"])
                    checked += 1
        self.assertEqual(checked, 12)

    def test_signed_gate_and_tamper_rejection(self):
        sec, pub, kid = self.make_keypair("gate")
        pins = {}
        sigs = {}
        arcs = {}
        for pg in ("16", "17"):
            rec = STORE / f"docker{pg}" / "safe"
            arcs[pg] = rec / "evidence.pcpe"
            pins[pg] = (rec / "manifest.sha256").read_text().strip()
            sigs[pg] = self.tmp / f"pg{pg}.sig"
            r = call(PCP, "sign", "--key", sec, "--bundle", arcs[pg], "--sha256", pins[pg], "--out", sigs[pg])
            self.assertEqual(r.returncode, 0, r.stderr.decode())

        def run_gate(pub_override=pub, sig16=sigs["16"], sig17=sigs["17"], arc17=arcs["17"], policy=POLICY):
            return call(
                PCP, "gate", "--plan", self.plan, "--policy", policy,
                "--pg16", arcs["16"], "--pin16", pins["16"], "--sig16", sig16,
                "--pg17", arc17, "--pin17", pins["17"], "--sig17", sig17,
                "--pubkey", pub_override,
            )

        # Valid signed Docker pair allows merge.
        ok = run_gate()
        self.assertEqual(ok.returncode, 0, ok.stderr.decode())
        doc = json.loads(ok.stdout)
        self.assertTrue(doc["allow"])
        self.assertTrue(doc["signatures_verified"])
        self.assertEqual(doc["signer_key_id"], kid)

        # Split policy still blocks even with valid signatures.
        sp = run_gate(policy=CI / "split-policy.json")
        self.assertEqual(sp.returncode, 1)
        self.assertFalse(json.loads(sp.stdout)["allow"])

        # Swapped PG16/PG17 signature fails closed.
        self.assertEqual(run_gate(sig16=sigs["17"], sig17=sigs["16"]).returncode, 3)

        # Wrong public key fails closed.
        _, wrong_pub, _ = self.make_keypair("wrong-gate")
        self.assertEqual(run_gate(pub_override=wrong_pub).returncode, 3)

        # Cross-domain replay (artifact sig passed as evidence sig) fails closed.
        art_sig = self.tmp / "art.sig"
        call(PCP, "sign", "--key", sec, "--file", arcs["16"], "--out", art_sig)
        self.assertEqual(run_gate(sig16=art_sig).returncode, 3)

        # Tampered archive fails closed.
        bad_arc = self.tmp / "bad17.pcpe"
        bad_arc.write_bytes(arcs["17"].read_bytes() + b"!")
        self.assertEqual(run_gate(arc17=bad_arc).returncode, 3)

        # Flipped signature byte fails closed.
        sig_doc = json.loads(sigs["16"].read_text())
        raw_sig = bytearray(b for b in __import__("base64").b64decode(sig_doc["signature_b64"]))
        raw_sig[0] ^= 0x01
        sig_doc["signature_b64"] = __import__("base64").b64encode(bytes(raw_sig)).decode("ascii")
        bad_sig = self.tmp / "bad16.sig"
        bad_sig.write_bytes((json.dumps(sig_doc, indent=2) + "\n").encode("utf-8"))
        self.assertEqual(run_gate(sig16=bad_sig).returncode, 3)

    def test_signed_ci_exchange_handoff(self):
        sec, pub, kid = self.make_keypair("ci")
        env = dict(
            os.environ,
            GITHUB_SHA="1" * 40,
            PCP_BASE="2" * 40,
            GITHUB_RUN_ID="77",
            GITHUB_RUN_ATTEMPT="1",
            GITHUB_REPOSITORY="local/fixture",
            GITHUB_STEP_SUMMARY=str(self.tmp / "summary.md"),
            PCP_BIN=str(PCP),
            PCP_SIGN_KEY=str(sec),
            PCP_SIGN_PUBKEY=str(pub),
        )
        received = self.tmp / "received"
        base = [sys.executable, "-I", CI / "exchange.py"]
        for pg in ("16", "17"):
            folder = received / f"pg{pg}"
            shutil.copytree(STORE / f"docker{pg}" / "safe", folder)
            out_file = self.tmp / f"out{pg}"
            env["GITHUB_OUTPUT"] = str(out_file)
            res = call(*base, "seal", folder, pg, env=env)
            self.assertEqual(res.returncode, 0, res.stderr.decode())
            self.assertTrue((folder / "evidence.sig").is_file())
            env[f"SEAL{pg}"] = out_file.read_text().strip().split("=")[1]
            rcpt = json.loads((folder / "receipt.json").read_text())
            self.assertEqual(rcpt["signer_key_id"], kid)
            self.assertEqual(rcpt["signature_sha256"], hashlib.sha256((folder / "evidence.sig").read_bytes()).hexdigest())

        dec = self.tmp / "decision"
        admit = call(*base, "admit", received, self.plan, dec, env=env)
        self.assertEqual(admit.returncode, 0, admit.stderr.decode())
        doc = json.loads((dec / "decision.json").read_text())
        self.assertTrue(doc["allow"])
        self.assertTrue(doc["signatures_verified"])
        self.assertEqual(doc["signer_key_id"], kid)
        self.assertIn(kid, (dec / "summary.md").read_text())

        # Remove evidence.sig -> fail closed
        (received / "pg17/evidence.sig").unlink()
        dec2 = self.tmp / "decision2"
        admit2 = call(*base, "admit", received, self.plan, dec2, env=env)
        self.assertEqual(admit2.returncode, 3)
        self.assertFalse(json.loads((dec2 / "decision.json").read_text())["allow"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
