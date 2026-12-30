"""Reproducible release packager for PgChangeProof.
Bundles the compiled binary, CycloneDX/SPDX SBOMs, installers, deterministic SHA256SUMS,
optional Ed25519 signature (SHA256SUMS.sig), and release-manifest.json.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tomllib
import zipfile

ROOT = Path(__file__).resolve().parents[1]
FIXED_ZIP_DATE = (2026, 12, 23, 0, 0, 0)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def write_deterministic_zip(archive_path: Path, src_bin: Path, arc_name: str):
    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        info = zipfile.ZipInfo(arc_name, date_time=FIXED_ZIP_DATE)
        info.compress_type = zipfile.ZIP_DEFLATED
        info.create_system = 3
        info.external_attr = (0o100755 << 16) if arc_name == "pgchangeproof" else (0o100644 << 16)
        zf.writestr(info, src_bin.read_bytes())


def detect_target(bin_path: Path) -> str:
    if sys.platform == "darwin":
        import platform
        if platform.machine().lower() not in ("aarch64", "arm64"):
            raise ValueError("Expected Apple Silicon")
        return "aarch64-apple-darwin"
    if bin_path.suffix.lower() == ".exe":
        return "x86_64-pc-windows"
    return "x86_64-unknown-linux"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--target", default="")
    parser.add_argument("--sign-key", type=Path, default=None)
    parser.add_argument("--pubkey", type=Path, default=None)
    parser.add_argument("--sbom-dir", type=Path, default=ROOT / "sbom")
    args = parser.parse_args()

    bin_path = args.binary.resolve()
    if not bin_path.is_file():
        sys.exit(f"Binary not found: {bin_path}")

    cargo_toml = tomllib.loads((ROOT / "Cargo.toml").read_text(encoding="utf-8"))
    version = cargo_toml["workspace"]["package"]["version"]
    target = args.target or detect_target(bin_path)
    out_dir = args.out_dir.resolve()
    if target != detect_target(bin_path):
        sys.exit("Archive target does not match the input binary")
    if bool(args.sign_key) != bool(args.pubkey):
        sys.exit("Supply both signing key and verification key")
    out_dir.mkdir(parents=True, exist_ok=False)

    # Smoke-check binary version before packaging.
    ver_res = subprocess.run([str(bin_path), "--version"], capture_output=True, text=True, timeout=15)
    if ver_res.returncode != 0 or ver_res.stdout.strip() != "pcp-cli " + version:
        sys.exit(f"Unexpected --version output: {ver_res.stdout!r} {ver_res.stderr!r}")

    arc_bin_name = "pgchangeproof.exe" if bin_path.suffix.lower() == ".exe" else "pgchangeproof"
    archive_name = f"pgchangeproof-{version}-{target}.zip"
    write_deterministic_zip(out_dir / archive_name, bin_path, arc_bin_name)

    cdx_name = f"pgchangeproof-{version}.cdx.json"
    spdx_name = f"pgchangeproof-{version}.spdx.json"
    for name in (cdx_name, spdx_name):
        src = args.sbom_dir / name
        if not src.is_file():
            sys.exit(f"Missing SBOM file: {src}. Run scripts/generate_sbom.py first.")
        shutil.copyfile(src, out_dir / name)

    for installer in ("install.sh", "install.ps1", "install.py"):
        shutil.copyfile(ROOT / "scripts" / installer, out_dir / installer)
    for meta in ("LICENSE", "CHANGELOG.md"):
        shutil.copyfile(ROOT / meta, out_dir / meta)

    # Build deterministic SHA256SUMS over all release payloads except SHA256SUMS* and manifest.
    files_to_sum = sorted(p.name for p in out_dir.iterdir() if p.is_file())
    sums_lines = [f"{sha256_file(out_dir / name)}  {name}" for name in files_to_sum]
    sums_path = out_dir / "SHA256SUMS"
    sums_bytes = ("\n".join(sums_lines) + "\n").encode("utf-8")
    sums_path.write_bytes(sums_bytes)

    signer_key_id = None
    sig_sha256 = None
    if args.sign_key:
        sig_path = out_dir / "SHA256SUMS.sig"
        sign_res = subprocess.run(
            [str(bin_path), "sign", "--key", str(args.sign_key), "--file", str(sums_path), "--out", str(sig_path)],
            capture_output=True, text=True, timeout=15
        )
        if sign_res.returncode != 0:
            sys.exit(f"Failed to sign SHA256SUMS: {sign_res.stderr}")
        sign_doc = json.loads(sign_res.stdout)
        signer_key_id = sign_doc["key_id"]
        sig_sha256 = sign_doc["signature_sha256"]
        if args.pubkey:
            ver_sig = subprocess.run(
                [str(bin_path), "verify-file", "--file", str(sums_path), "--sig", str(sig_path), "--pubkey", str(args.pubkey)],
                capture_output=True, text=True, timeout=15
            )
            if ver_sig.returncode != 0:
                sys.exit(f"Signature self-verification failed: {ver_sig.stderr}")

    manifest = {
        "schema": "pgchangeproof.release/1",
        "version": version,
        "target": target,
        "archive": archive_name,
        "archive_sha256": sha256_file(out_dir / archive_name),
        "binary_sha256": sha256_file(bin_path),
        "cdx_sbom": cdx_name,
        "cdx_sha256": sha256_file(out_dir / cdx_name),
        "spdx_sbom": spdx_name,
        "spdx_sha256": sha256_file(out_dir / spdx_name),
        "sha256sums_sha256": hashlib.sha256(sums_bytes).hexdigest(),
        "signed": signer_key_id is not None,
        "signer_key_id": signer_key_id,
        "signature_sha256": sig_sha256,
        "files": files_to_sum,
    }
    (out_dir / "release-manifest.json").write_bytes((json.dumps(manifest, indent=2) + "\n").encode("utf-8"))
    if args.sign_key:
        desc = out_dir / "release-manifest.json"
        sig = out_dir / "release-manifest.json.sig"
        subprocess.run([bin_path, "sign", "--key", args.sign_key, "--file", desc, "--out", sig],
                       check=True, stdout=subprocess.DEVNULL, timeout=15)
        subprocess.run([bin_path, "verify-file", "--file", desc, "--sig", sig, "--pubkey", args.pubkey],
                       check=True, stdout=subprocess.DEVNULL, timeout=15)
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
