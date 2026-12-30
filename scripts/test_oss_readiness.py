"""Verify OSS governance files, version consistency, SBOM hygiene, and absence of leaked secret keys."""
import json
import os
from pathlib import Path
import subprocess
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BIN = ROOT / ("target/release/pgchangeproof.exe" if os.name == "nt" else "target/release/pgchangeproof")
if not DEFAULT_BIN.is_file():
    DEFAULT_BIN = ROOT / ("bin/pgchangeproof.exe" if os.name == "nt" else "bin/pgchangeproof")
PCP = Path(os.environ.get("PCP_BIN", DEFAULT_BIN)).resolve()

REQUIRED_FILES = [
    "LICENSE",
    "README.md",
    "CHANGELOG.md",
    "CONTRIBUTING.md",
    "CODE_OF_CONDUCT.md",
    "SECURITY.md",
    "docs/OSS-LAUNCH.md",
    "docs/WEB.md",
    "docs/SECURITY.md",
    "docs/RELEASE.md",
    "docs/CLI.md",
    "docs/FAILOVER.md",
    "docs/INCIDENT.md",
    "docs/SUPPORT.md",
    ".github/pull_request_template.md",
    ".github/ISSUE_TEMPLATE/bug_report.yml",
    ".github/ISSUE_TEMPLATE/feature_request.yml",
    "web/site-manifest.json",
]


class OssReadinessTests(unittest.TestCase):
    def test_required_oss_files_present_and_nonempty(self):
        for rel in REQUIRED_FILES:
            path = ROOT / rel
            self.assertTrue(path.is_file(), f"Missing OSS file: {rel}")
            self.assertGreater(path.stat().st_size, 100, f"File unexpectedly small: {rel}")

    def test_version_alignment_across_workspace_and_artifacts(self):
        cargo = tomllib.loads((ROOT / "Cargo.toml").read_text(encoding="utf-8"))
        version = cargo["workspace"]["package"]["version"]
        self.assertIn(f"## {version}", (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))

        ver = subprocess.run([str(PCP), "--version"], capture_output=True, text=True, timeout=15)
        self.assertEqual(ver.returncode, 0, ver.stderr)
        self.assertIn(version, ver.stdout)

        sbom_dir = ROOT / "sbom"
        expected_sboms = {f"pgchangeproof-{version}.cdx.json", f"pgchangeproof-{version}.spdx.json"}
        actual_sboms = {p.name for p in sbom_dir.iterdir() if p.is_file()}
        self.assertEqual(actual_sboms, expected_sboms, f"Unexpected SBOM directory entries: {actual_sboms}")

        deps_md = (ROOT / "docs/DEPENDENCIES.md").read_text(encoding="utf-8")
        self.assertIn(version, deps_md)

        site_manifest = json.loads((ROOT / "web/site-manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(site_manifest["schema"], "pgchangeproof.site-manifest/1")
        self.assertEqual(site_manifest["version"], version)
        self.assertEqual(site_manifest["status"], "public-preview")

        kr = json.loads((ROOT / "keys/demo-keyring.json").read_text(encoding="utf-8"))
        self.assertEqual(kr["schema"], "pgchangeproof.keyring/1")
        self.assertTrue(any(k["active"] for k in kr["keys"]))

        # Verify workspace lint unsafe_code = "forbid"
        self.assertEqual(cargo["workspace"]["lints"]["rust"]["unsafe_code"], "forbid")

    def test_no_secret_keys_in_dist_or_unexpected_paths(self):
        for folder in (ROOT / "dist", ROOT / "web", ROOT / "docs", ROOT / "sbom", ROOT / "keys"):
            if not folder.exists():
                continue
            for p in folder.rglob("*"):
                if not p.is_file():
                    continue
                self.assertNotEqual(p.suffix, ".key", f"Unexpected .key file: {p}")
                if p.stat().st_size <= 16384 and p.suffix in (".json", ".pub", ".txt", ".md", ".html", ".yml", ".sh", ".ps1"):
                    content = p.read_text(encoding="utf-8", errors="ignore")
                    leaked = "pgchangeproof.secret-key/1" in content and "seed_b64" in content
                    self.assertFalse(leaked, f"Secret key payload leaked in: {p}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
