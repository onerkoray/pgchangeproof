"""Create a signed source and lab snapshot. Supply a trusted binary and an external signing key."""
import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile
import tomllib
from privacy import inspect_bytes

ROOT = Path(__file__).resolve().parents[1]
EXCLUDE = {"target", ".git", "runs", ".tools", "__pycache__", ".pytest_cache", ".venv"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sign-key", type=Path, required=True)
    ap.add_argument("--pubkey", type=Path, required=True)
    ap.add_argument("--binary", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--source-only", action="store_true", help="Omit executables and generated distribution assets")
    args = ap.parse_args()
    cli = args.binary.resolve(strict=True)
    private = args.sign_key.resolve(strict=True)
    version = tomllib.loads((ROOT/"Cargo.toml").read_text())["workspace"]["package"]["version"]
    if private.is_relative_to(ROOT) or args.out.resolve().is_relative_to(ROOT):
        ap.error("The signing key and output must be outside the workspace")
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)/("pgchangeproof-"+version)
        root.mkdir()
        inventory = []
        for src in sorted(ROOT.rglob("*"), key=lambda f: f.relative_to(ROOT).as_posix()):
            rel = src.relative_to(ROOT)
            if args.source_only and (rel.parts[0] in {"bin","dist"} or rel.suffix == ".html"):
                continue
            if EXCLUDE.intersection(rel.parts) or rel.as_posix() in ("SHA256SUMS","SHA256SUMS.sig"):
                continue
            if src.is_symlink() or src.suffix in (".key",".pem",".pfx",".log",".pyc",".env") or src.name == ".env":
                raise ValueError("Unexpected distribution member: "+str(rel))
            if src.is_dir():
                continue
            if not src.is_file():
                raise ValueError("Expected a regular file")
            data = src.read_bytes()
            inspect_bytes(rel.as_posix(), data)
            if b'"seed_b64":' in data and b'"schema": "pgchangeproof.secret-key/1"' in data and src.suffix not in {".rs",".py"}:
                raise ValueError("Refusing private material")
            dst = root/rel
            dst.parent.mkdir(exist_ok=True, parents=True)
            dst.write_bytes(data)
            inventory.append(hashlib.sha256(data).hexdigest()+"  "+rel.as_posix()+"\n")
        sums = root/"SHA256SUMS"
        sig = root/"SHA256SUMS.sig"
        sums.write_bytes("".join(inventory).encode())
        subprocess.run([cli,"sign","--key",private,"--file",sums,"--out",sig],check=True)
        subprocess.run([cli,"verify-sums","--strict","--sums",sums,"--sig",sig,"--pubkey",args.pubkey],check=True)
        with zipfile.ZipFile(args.out, "x") as z:
            for f in sorted(root.rglob("*")):
                if f.is_file():
                    info = zipfile.ZipInfo(f.relative_to(root.parent).as_posix(),(2026,12,26,0,0,0))
                    info.create_system = 3
                    runnable = f.name in {"pgchangeproof","pgchangeproof-musl"} or f.suffix == ".sh"
                    info.external_attr = (0o100755 if runnable else 0o100644) << 16
                    z.writestr(info, f.read_bytes(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)


if __name__ == "__main__":
    main()
