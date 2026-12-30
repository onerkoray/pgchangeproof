"""Verify deterministic offline CycloneDX 1.5 and SPDX 2.3 SBOM generation and Cargo.lock coverage."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[1]
GEN = ROOT / "scripts/generate_sbom.py"


class SbomTests(unittest.TestCase):
    def test_check_mode_passes(self):
        res = subprocess.run([sys.executable, str(GEN), "--check"], capture_output=True, text=True, timeout=30)
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)

    def test_determinism_and_full_coverage(self):
        lock = tomllib.loads((ROOT / "Cargo.lock").read_text(encoding="utf-8"))
        lock_pkgs = {(p["name"], p["version"]): p.get("checksum") for p in lock["package"]}
        cargo_toml = tomllib.loads((ROOT / "Cargo.toml").read_text(encoding="utf-8"))
        version = cargo_toml["workspace"]["package"]["version"]

        with tempfile.TemporaryDirectory() as d1, tempfile.TemporaryDirectory() as d2:
            r1 = subprocess.run([sys.executable, str(GEN), "--out-dir", d1], capture_output=True, text=True, timeout=30)
            r2 = subprocess.run([sys.executable, str(GEN), "--out-dir", d2], capture_output=True, text=True, timeout=30)
            self.assertEqual(r1.returncode, 0, r1.stderr)
            self.assertEqual(r2.returncode, 0, r2.stderr)

            cdx_name = f"pgchangeproof-{version}.cdx.json"
            spdx_name = f"pgchangeproof-{version}.spdx.json"
            b1_cdx = (Path(d1) / cdx_name).read_bytes()
            b2_cdx = (Path(d2) / cdx_name).read_bytes()
            b1_spdx = (Path(d1) / spdx_name).read_bytes()
            b2_spdx = (Path(d2) / spdx_name).read_bytes()
            self.assertEqual(hashlib.sha256(b1_cdx).hexdigest(), hashlib.sha256(b2_cdx).hexdigest())
            self.assertEqual(hashlib.sha256(b1_spdx).hexdigest(), hashlib.sha256(b2_spdx).hexdigest())

            cdx = json.loads(b1_cdx)
            self.assertEqual(cdx["bomFormat"], "CycloneDX")
            self.assertEqual(cdx["specVersion"], "1.5")
            cdx_pkgs = {(c["name"], c["version"]): c for c in cdx["components"]}
            self.assertEqual(set(cdx_pkgs.keys()), set(lock_pkgs.keys()))
            for key, checksum in lock_pkgs.items():
                comp = cdx_pkgs[key]
                self.assertEqual(comp["purl"], f"pkg:cargo/{key[0]}@{key[1]}")
                if checksum:
                    self.assertEqual(comp["hashes"], [{"alg": "SHA-256", "content": checksum}])
                self.assertTrue(len(comp["licenses"]) >= 1, f"Missing license for {key}")

            spdx = json.loads(b1_spdx)
            self.assertEqual(spdx["spdxVersion"], "SPDX-2.3")
            self.assertEqual(spdx["dataLicense"], "CC0-1.0")
            spdx_pkgs = {(p["name"], p["versionInfo"]) for p in spdx["packages"] if p["SPDXID"] != "SPDXRef-DOCUMENT-ROOT"}
            self.assertEqual(spdx_pkgs, set(lock_pkgs.keys()))


if __name__ == "__main__":
    unittest.main(verbosity=2)
