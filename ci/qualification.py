"""Build and independently replay a release qualification archive. No signing key is used."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import tomllib
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ci"))
from stage import stage

VERSION = tomllib.loads((ROOT / "Cargo.toml").read_text())["workspace"]["package"]["version"]
MAJORS = ("16", "17", "18")
TARGETS = ("x86_64-unknown-linux-gnu", "x86_64-pc-windows-msvc", "aarch64-apple-darwin")
FILES = {"pg" + v + "/" + name for v in MAJORS for name in ("evidence.pcpe", "manifest.sha256")}
GATE = ["--require-pg18", "--require-current-engine", "--require-schema-match", "--max-risk", "49"]


def check(ok):
    if not ok:
        raise ValueError("invalid qualification")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()


def read(path, maximum):
    check(not path.is_symlink() and path.is_file() and 0 < path.stat().st_size <= maximum)
    return path.read_bytes()


def identity(repository, commit, run, attempt):
    check(re.fullmatch(r"[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+", repository))
    check(re.fullmatch("[0-9a-f]{40}", commit))
    for n in (run, attempt):
        check(re.fullmatch("[1-9][0-9]{0,19}", n))
    return dict(repository=repository, commit=commit, run=run, attempt=attempt,
                ref="refs/tags/v" + VERSION, workflow=".github/workflows/release.yml")


def decide(evidence, verifier, *, lab=False):
    with tempfile.TemporaryDirectory() as tmp:
        plan = Path(tmp) / "staged"
        stage(ROOT/"examples/qualification/accepted" if lab else ROOT, plan)
        argv = [verifier, "gate", "--plan", plan/"plan.json", "--policy", ROOT/"ci/policy.json", *GATE]
        for pg in MAJORS:
            pin = evidence[f"pg{pg}/manifest.sha256"]
            check(re.fullmatch(rb"[a-f0-9]{64}\n", pin))
            archive = Path(tmp) / (pg + ".pcpe")
            archive.write_bytes(evidence[f"pg{pg}/evidence.pcpe"])
            argv += ["--pg" + pg, archive, "--pin" + pg, pin.decode().strip()]
        result = subprocess.run(argv, capture_output=True, timeout=60, check=True)
        report = json.loads(result.stdout)
        check(report["allow"] is True and report["runtime"] == "docker")
        check([r["postgres"].split(".")[0] for r in report["versions"]] == list(MAJORS))
        check(all(r["engine"] == VERSION and r["effective"] == "pass" for r in report["versions"]))
        return canonical(report)


def build(received, candidates, origin, verifier, dest, *, lab=False):
    check(not received.is_symlink() and not candidates.is_symlink())
    check({p.name for p in received.iterdir()} == {"pg"+v for v in MAJORS})
    evidence = {}
    for v in MAJORS:
        folder = received / ("pg"+v)
        check(not folder.is_symlink() and {p.name for p in folder.iterdir()} == {"evidence.pcpe","manifest.sha256"})
        for f in folder.iterdir():
            evidence[folder.name+"/"+f.name] = read(f, 32*1024**2)
    result = decide(evidence, verifier, lab=lab)
    targets = TARGETS[:1] if lab else TARGETS
    expected = {f"candidate-{t}-{origin['attempt']}": t for t in targets}
    check({p.name for p in candidates.iterdir()} == set(expected))
    package_hashes = {}
    for folder, target in expected.items():
        parent = candidates / folder
        name = f"pgchangeproof-v{VERSION}-{target}.zip"
        check(not parent.is_symlink() and [p.name for p in parent.iterdir()] == [name])
        package_hashes[target] = sha(read(parent / name, 128*1024**2))
    check(len(set(package_hashes.values())) == len(targets))
    request = dict(schema="pgchangeproof.qualification/1", scope="lab" if lab else "release",
                   source=origin, version=VERSION, decision_sha256=sha(result), targets=package_hashes)
    contents = {**evidence, "decision.json": result, "qualification.json": canonical(request)}
    with zipfile.ZipFile(dest, "x") as z:
        for name, data in sorted(contents.items()):
            info = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            z.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED)
    return request


def verify(raw, origin, verifier, *, lab=False):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        check(sorted(z.namelist()) == sorted(FILES | {"decision.json","qualification.json"}))
        check(all(i.file_size <= 32*1024**2 for i in z.infolist()))
        check(sum(i.file_size for i in z.infolist()) <= 100*1024**2)
        request = json.loads(z.read("qualification.json"))
        decision = decide({name: z.read(name) for name in FILES}, verifier, lab=lab)
        check(decision == z.read("decision.json"))
        hashes = request["targets"]
        check(set(hashes) == set(TARGETS[:1] if lab else TARGETS))
        check(all(re.fullmatch("[0-9a-f]{64}", h) for h in hashes.values()))
        check(len(set(hashes.values())) == len(hashes))
        expected = dict(schema="pgchangeproof.qualification/1", scope="lab" if lab else "release",
                        source=origin, version=VERSION, decision_sha256=sha(decision), targets=hashes)
        check(z.read("qualification.json") == canonical(expected))
        return expected


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    for option in ("received", "candidates", "verifier", "out"):
        ap.add_argument("--"+option, type=Path, required=True)
    a = ap.parse_args()
    ctx = identity(*(os.environ[k] for k in ("GITHUB_REPOSITORY","GITHUB_SHA","GITHUB_RUN_ID","GITHUB_RUN_ATTEMPT")))
    check(os.environ["GITHUB_REF"] == ctx["ref"] and os.environ["GITHUB_EVENT_NAME"] == "push")
    build(a.received, a.candidates, ctx, a.verifier, a.out)
    print("Qualified three release targets against PostgreSQL 16, 17 and 18")
