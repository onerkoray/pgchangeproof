"""Signed release installation and inventory checks. All keys and destinations are temporary."""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from test_gate import ROOT, PCP, call


class Delivery(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.pub = self.root/"test.pub"
        self.sec = self.root/"test.key"
        self.dist = self.root/"dist"
        self.bin = self.root/"installed"/PCP.name
        self.bin.parent.mkdir()
        self.bin.write_bytes(b"prior")
        self.assertEqual(call(PCP, "keygen", "--secret", self.sec, "--public", self.pub).returncode, 0)
        if os.name == "posix":
            self.assertEqual(self.sec.stat().st_mode & 0o777, 0o600)
        self.make = [sys.executable, ROOT/"scripts/package_release.py", "--out-dir", self.dist,
                     "--binary", PCP, "--sign-key", self.sec, "--pubkey", self.pub]
        result = call(*self.make)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.install = [sys.executable, "-I", ROOT/"scripts/install.py", "--from", self.dist,
                        "--prefix", self.bin.parent, "--pubkey", self.pub, "--verifier", PCP]

    def rejected(self, *options):
        self.assertNotEqual(call(*self.install, *options).returncode, 0)
        self.assertEqual(self.bin.read_bytes(), b"prior")

    def test_reject_changes_before_replacement(self):
        for name in ["release-manifest.json", "release-manifest.json.sig", "SHA256SUMS.sig",
                     "SHA256SUMS", "install.py", next(self.dist.glob("*.cdx.json")).name]:
            with self.subTest(name=name):
                path = self.dist/name
                original = path.read_bytes()
                path.write_bytes(original+b"!")
                self.rejected()
                path.write_bytes(original)
        self.rejected("--version", "0.0.0")
        self.rejected("--pubkey", ROOT/"keys/demo-ci.pub")
        extra = self.dist/"pgchangeproof-extra.zip"
        extra.write_bytes(b"extra")
        self.rejected()
        extra.unlink()
        self.assertEqual(call(*self.install).returncode, 0)
        self.assertEqual(self.bin.read_bytes(), PCP.read_bytes())

    def test_existing_package_preserved(self):
        archive = next(self.dist.glob("*.zip"))
        old = archive.read_bytes()
        self.assertNotEqual(call(*self.make).returncode, 0)
        self.assertEqual(archive.read_bytes(), old)

    def test_strict_inventory(self):
        root = self.root/"files"
        root.mkdir()
        shutil.copyfile(self.dist/"SHA256SUMS",root/"SHA256SUMS")
        shutil.copyfile(self.dist/"SHA256SUMS.sig",root/"SHA256SUMS.sig")
        for line in (root/"SHA256SUMS").read_text().splitlines():
            name = line[66:]
            shutil.copyfile(self.dist/name, root/name)
        args = [PCP, "verify-sums", "--sums",root/"SHA256SUMS","--sig",root/"SHA256SUMS.sig","--pubkey",self.pub]
        self.assertTrue(json.loads(call(*args, "--strict").stdout)["strict"])
        (root/"extra").write_text("extra")
        self.assertEqual(call(*args).returncode, 0)
        self.assertEqual(call(*args,"--strict").returncode, 3)
        if os.name == "posix":
            (root/"extra").unlink()
            (root/"extra").symlink_to(self.bin)
            self.assertEqual(call(*args,"--strict").returncode, 3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
