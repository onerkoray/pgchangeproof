"""Offline signed installation with a separate verifier. Python 3.11+, no pip dependencies."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import re
import stat
import subprocess
import sys
import tempfile
import zipfile


def require(value):
    if not value:
        raise ValueError("invalid release")


def read(path, limit):
    meta = path.lstat()
    require(stat.S_ISREG(meta.st_mode) and 0 < meta.st_size <= limit)
    require(not getattr(meta, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    require(len(data) == meta.st_size)
    return data


def sha(data):
    return hashlib.sha256(data).hexdigest()


def install(a):
    source = a.source
    require(source.is_dir() and not source.is_symlink())
    machine = platform.machine().lower()
    mac = sys.platform == "darwin" and machine in ("aarch64", "arm64")
    require(mac or (machine in ("x86_64", "amd64") and sys.platform in ("linux", "win32")))
    windows = sys.platform == "win32"
    target = "aarch64-apple-darwin" if mac else "x86_64-pc-windows" if windows else "x86_64-unknown-linux"
    binary = "pgchangeproof.exe" if windows else "pgchangeproof"
    verifier = a.verifier.resolve(strict=True)
    require(a.pubkey.is_file() and not a.pubkey.is_symlink())
    # Copy the small signed descriptors first. Never execute an archive to verify itself.
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        def verify(name):
            return json.loads(subprocess.check_output([
                verifier, "verify-file", "--file", root/name, "--sig", root/(name+".sig"),
                "--pubkey", a.pubkey], timeout=20))
        signed = {"SHA256SUMS","release-manifest.json"}
        for name in signed:
            for ext in ("", ".sig"):
                (root/(name+ext)).write_bytes(read(source/(name+ext), 65536))
        sums = verify("SHA256SUMS")
        meta = verify("release-manifest.json")
        doc = json.loads((root/"release-manifest.json").read_bytes())
        version = doc["version"]
        require(doc["schema"] == "pgchangeproof.release/1" and doc["target"] == target and doc["signed"] is True)
        require(re.fullmatch(r"[0-9]+[.][0-9]+[.][0-9]+", version))
        require(not a.version or a.version == version)
        require(sums["key_id"] == meta["key_id"] == doc["signer_key_id"])
        require(sha((root/"SHA256SUMS").read_bytes()) == doc["sha256sums_sha256"])
        require(sha((root/"SHA256SUMS.sig").read_bytes()) == doc["signature_sha256"])
        name = f"pgchangeproof-{version}-{target}.zip"
        files = {name, "install.py", "install.sh", "install.ps1", "LICENSE", "CHANGELOG.md",
                 f"pgchangeproof-{version}.cdx.json", f"pgchangeproof-{version}.spdx.json"}
        require(doc["archive"] == name and doc["files"] == sorted(files))
        require({p.name for p in source.iterdir()} == files | signed | {n+".sig" for n in signed})
        lines = []
        for f in sorted(files):
            data = read(source/f, (64 if f == name else 8) * 1024**2)
            if f == name:
                archive = data
            lines.append(f"{sha(data)}  {f}\n")
        require("".join(lines).encode() == (root/"SHA256SUMS").read_bytes())
        require(sha(archive) == doc["archive_sha256"])
        with zipfile.ZipFile(io.BytesIO(archive)) as z:
            require(z.namelist() == [binary])
            info = z.infolist()[0]
            require(0 < info.file_size <= 128*1024**2 and stat.S_ISREG(info.external_attr >> 16))
            payload = z.read(info)
        require(sha(payload) == doc["binary_sha256"])
    prefix = a.prefix
    require(not prefix.is_symlink())
    prefix.mkdir(parents=True, exist_ok=True)
    dest = prefix/binary
    require(not dest.is_symlink() and (not dest.exists() or dest.is_file()))
    with tempfile.TemporaryDirectory(dir=prefix) as work:
        staged = Path(work)/binary
        staged.write_bytes(payload)
        staged.chmod(0o755)
        output = subprocess.check_output([staged, "--version"], timeout=20, text=True)
        require(output.strip() == "pcp-cli "+version)
        os.replace(staged, dest)
    print(json.dumps(dict(version=version, binary_sha256=sha(payload), signer=doc["signer_key_id"], file=dest.name)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--from", dest="source", type=Path, required=True)
    parser.add_argument("--prefix", type=Path, default=Path.home()/".local/bin")
    parser.add_argument("--pubkey", type=Path, required=True)
    parser.add_argument("--verifier", type=Path, required=True)
    parser.add_argument("--version")
    try:
        install(parser.parse_args())
    except (OSError, KeyError, ValueError, TypeError, subprocess.SubprocessError, zipfile.BadZipFile):
        sys.exit("Release verification or installation failed. Existing installation preserved.")
