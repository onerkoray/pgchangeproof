"""Native build helper for release.yml. No credentials are needed in build jobs."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import tomllib
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"scripts"))
from privacy import audit

VERSION = tomllib.loads((ROOT/"Cargo.toml").read_text())["workspace"]["package"]["version"]
TARGETS = {"x86_64-pc-windows-msvc": "win32", "aarch64-apple-darwin": "darwin",
           "x86_64-unknown-linux-gnu": "linux"}


def validate(target, ref, event):
    if target not in TARGETS or TARGETS[target] != sys.platform:
        raise ValueError("unsupported native runner")
    if event == "push" and ref != "refs/tags/v"+VERSION:
        raise ValueError("tag must match Cargo.toml")
    if event not in ("push","workflow_dispatch"):
        raise ValueError("unexpected event")


def prepare():
    cargo = Path(os.environ.get("CARGO_HOME", Path.home()/".cargo"))
    flags = ["--remap-path-prefix="+str(ROOT)+"=/src",
             "--remap-path-prefix="+str(cargo)+"=/cargo",
             "--remap-path-prefix="+str(Path.home())+"=/builder", "-Cstrip=symbols"]
    with open(os.environ["GITHUB_ENV"],"a",encoding="utf-8") as env:
        print("CARGO_ENCODED_RUSTFLAGS="+"\x1f".join(flags),file=env)
        print("PCP_BIN="+str(binary(os.environ["TARGET"])),file=env)


def binary(target):
    return ROOT/"target"/target/"release"/("pgchangeproof.exe" if target.endswith("msvc") else "pgchangeproof")


def package(target, cli, output):
    env = dict(os.environ, PCP_BIN=str(cli), PYTHONDONTWRITEBYTECODE="1")
    for script in ("test_release.py", "test_delivery.py"):
        subprocess.run([sys.executable,ROOT/"scripts"/script], check=True,env=env)
    with tempfile.TemporaryDirectory() as td:
        folder = Path(td)/"payload"
        subprocess.run([sys.executable,ROOT/"scripts/package_release.py","--binary",cli,
                        "--out-dir",folder],check=True,env=env)
        audit(folder)
        output.mkdir(exist_ok=False)
        dest = output/f"pgchangeproof-v{VERSION}-{target}.zip"
        with zipfile.ZipFile(dest,"x") as z:
            for f in sorted(folder.iterdir()):
                info=zipfile.ZipInfo(f.name,(2026,12,24,0,0,0))
                info.create_system=3
                info.external_attr=0o100644 << 16
                z.writestr(info,f.read_bytes(),compress_type=zipfile.ZIP_DEFLATED)
        audit(dest)
        from promote import unpack
        unpack(dest.read_bytes(),target)
        return dest


if __name__ == "__main__":
    target = os.environ["TARGET"]
    validate(target, os.environ["GITHUB_REF"],os.environ["GITHUB_EVENT_NAME"])
    if sys.argv[1:] == ["prepare"]:
        prepare()
    elif sys.argv[1:] == ["package"]:
        package(target,binary(target),ROOT/"candidate")
    else:
        sys.exit("Expected prepare or package")
