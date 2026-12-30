"""Promote a separately approved CI candidate using an offline Ed25519 signer."""
import argparse
import re
import hashlib
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import tomllib
import zipfile
sys.path.insert(0, str(Path(__file__).resolve().parent))
from privacy import inspect_bytes

ROOT = Path(__file__).resolve().parents[1]
VERSION = tomllib.loads((ROOT/"Cargo.toml").read_text())["workspace"]["package"]["version"]
TARGETS = {"x86_64-unknown-linux-gnu":"x86_64-unknown-linux",
           "x86_64-pc-windows-msvc":"x86_64-pc-windows",
           "aarch64-apple-darwin":"aarch64-apple-darwin"}


def require(condition):
    if not condition:
        raise ValueError("release contract rejected")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def unpack(raw, target):
    """Only read exact members in memory. Never load a candidate binary or installer."""
    inspect_bytes("candidate.zip", raw)
    short = TARGETS[target]
    prefix = f"pgchangeproof-{VERSION}"
    archive = f"{prefix}-{short}.zip"
    cdx, spdx = prefix+".cdx.json", prefix+".spdx.json"
    extras = {n:ROOT/n for n in ["LICENSE","CHANGELOG.md"]}
    extras.update({n:ROOT/"scripts"/n for n in ("install.py","install.sh","install.ps1")})
    extras.update({n:ROOT/"sbom"/n for n in [cdx,spdx]})
    names = sorted([archive, *extras])
    with zipfile.ZipFile(io.BytesIO(raw)) as outer:
        require(sorted(outer.namelist()) == sorted(names + ["release-manifest.json","SHA256SUMS"]))
        contents = {n:outer.read(n) for n in outer.namelist()}
    require(all(contents[n] == path.read_bytes() for n,path in extras.items()))
    require(contents["SHA256SUMS"] == "".join(f"{sha(contents[n])}  {n}\n" for n in names).encode())
    with zipfile.ZipFile(io.BytesIO(contents[archive])) as inner:
        require(inner.namelist() == ["pgchangeproof.exe" if target.endswith("msvc") else "pgchangeproof"])
        info = inner.infolist()[0]
        require(stat.S_ISREG(info.external_attr >> 16))
        binary = inner.read(info)
    if target.endswith("msvc"):
        offset = int.from_bytes(binary[60:64], "little")
        require(binary[:2] == b"MZ" and binary[offset:offset+6] == b"PE\0\0\x64\x86")
    elif target.endswith("darwin"):
        require(binary[:8] == bytes.fromhex("cffaedfe0c000001"))
    else:
        require(binary[:6] == b"\x7fELF\x02\x01" and binary[18:20] == b"\x3e\0")
    manifest = dict(schema="pgchangeproof.release/1",version=VERSION,target=short,
                    archive=archive,archive_sha256=sha(contents[archive]),binary_sha256=sha(binary),
                    cdx_sbom=cdx,cdx_sha256=sha(contents[cdx]),spdx_sbom=spdx,spdx_sha256=sha(contents[spdx]),
                    sha256sums_sha256=sha(contents["SHA256SUMS"]),signed=False,signer_key_id=None,
                    signature_sha256=None,files=names)
    require(json.loads(contents.pop("release-manifest.json")) == manifest)
    return contents,manifest


def _sign_payload(a, approval):
    require(a.candidate.stat().st_size <= 128*1024**2)
    raw = a.candidate.read_bytes()
    require(sha(raw) == a.approved_sha256)
    payload,manifest = unpack(raw,a.target)
    require(not a.key.is_symlink() and a.key.is_file() and not a.key.resolve().is_relative_to(ROOT))
    require(not a.pubkey.is_symlink() and a.pubkey.is_file())
    if os.name == "posix":
        require(a.key.stat().st_mode & 0o077 == 0)
    pub = json.loads(a.pubkey.read_bytes())
    require(pub["schema"] == "pgchangeproof.public-key/1")
    require(pub["key_id"] not in {json.loads(p.read_bytes())["key_id"] for p in (ROOT/"keys").glob("*.pub")})
    require(not a.out.exists() and not a.out.is_symlink())
    a.out.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=a.out.parent) as tmp:
        folder = Path(tmp)/"release"
        folder.mkdir(mode=0o700)
        for name,data in payload.items():
            (folder/name).write_bytes(data)
        def sign(name):
            file,sig = folder/name,folder/(name+".sig")
            for op,opt,path in [("sign","--key",a.key),("verify-file","--pubkey",a.pubkey)]:
                cmd = [a.verifier,op,opt,path,"--file",file,"--out" if op=="sign" else "--sig",sig]
                res = subprocess.run(cmd,capture_output=True,timeout=30,check=True)
                require(json.loads(res.stdout)["key_id"] == pub["key_id"])
            return sha(sig.read_bytes())
        require(authority(a, int(time.time()))[0] == approval["authority_sha256"])
        require(int(time.time()) < approval["expires"])
        manifest["promotion"] = dict(schema="pgchangeproof.promotion/1", scope=approval["scope"],
            approval_sha256=sha(q.canonical(approval)),authority_sha256=approval["authority_sha256"],
            qualification_sha256=approval["qualification_sha256"],candidate_sha256=a.approved_sha256,
            decision_sha256=approval["decision_sha256"])
        if approval["daily"] is not None:
            manifest["promotion"]["daily"]=approval["daily"]
        manifest.update(signed=True,signer_key_id=pub["key_id"],signature_sha256=sign("SHA256SUMS"))
        (folder/"release-manifest.json").write_bytes((json.dumps(manifest,indent=2)+"\n").encode())
        sign("release-manifest.json")
        require(not a.out.exists() and not a.out.is_symlink())
        folder.rename(a.out)
    return dict(target=a.target,version=VERSION,approved_sha256=a.approved_sha256,signer=pub["key_id"])


# The protected release path has two independent operators. Neither executes the candidate.
import time
sys.path.insert(0, str(ROOT/"ci"))
import qualification as q


def check_gh(file, source):
    """Use the GitHub API to resolve the repository identity at approval time."""
    subprocess.run(["gh", "attestation", "verify", file, "--repo", source["repository"],
                    "--signer-workflow", source["repository"]+"/"+source["workflow"],
                    "--source-ref", source["ref"], "--source-digest", source["commit"],
                    "--deny-self-hosted-runners"], check=True, capture_output=True, timeout=120)


def private(path):
    require(path.is_file() and not path.is_symlink() and not path.resolve().is_relative_to(ROOT))
    if os.name == "posix":
        require(path.stat().st_mode & 0o077 == 0)


def trust(path):
    raw = q.read(path, 8192)
    pub = json.loads(raw)
    require(pub["schema"] == "pgchangeproof.public-key/1" and pub["algorithm"] == "ed25519")
    require(pub["public_b64"] not in {json.loads(p.read_bytes())["public_b64"]
                                       for p in (ROOT/"keys").glob("*.pub")})
    return pub["key_id"], sha(raw)


def prepare_authority(a):
    """Prepare public policy bytes for independent review. No secret is read."""
    require(re.fullmatch(r"[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+", a.repository))
    require(not a.authority.resolve().is_relative_to(ROOT) and 1 <= a.hours <= 744)
    reviewer, review_pin = trust(a.approver)
    signer, signing_pin = trust(a.pubkey)
    revoked = sorted(set(a.revoke))
    require(reviewer != signer and not {reviewer, signer}.intersection(revoked))
    require(all(re.fullmatch("[a-f0-9]{16}", k) for k in revoked))
    now = int(time.time())
    policy = dict(schema="pgchangeproof.authority/1", repository=a.repository,
                  version=VERSION, target=a.target, valid_from=now, expires=now+a.hours*3600,
                  approver_sha256=review_pin, release_key_sha256=signing_pin, revoked=revoked)
    raw = q.canonical(policy)
    require(len(raw) <= 16384)
    with a.authority.open("xb") as out:
        out.write(raw)
    return dict(status="prepared", authority_sha256=sha(raw), expires=policy["expires"])


def authority(a, now):
    """Require an independently pinned, current policy at both signing stations."""
    path = a.authority
    require(not path.resolve().is_relative_to(ROOT))
    raw = q.read(path, 16384)
    require(sha(raw) == a.authority_sha256)
    policy = json.loads(raw)
    require(isinstance(policy, dict) and raw == q.canonical(policy))
    require(set(policy) == {"schema","repository","version","target","valid_from","expires",
                            "approver_sha256","release_key_sha256","revoked"})
    require(policy["schema"] == "pgchangeproof.authority/1")
    require(policy["repository"] == a.repository and policy["version"] == VERSION and
            policy["target"] == a.target)
    require(type(policy["valid_from"]) is int and type(policy["expires"]) is int)
    require(policy["valid_from"] <= now < policy["expires"] <= policy["valid_from"] + 31*86400)
    reviewer, reviewer_digest = trust(a.approver)
    signer, signer_digest = trust(a.pubkey)
    require(reviewer != signer and policy["approver_sha256"] == reviewer_digest and
            policy["release_key_sha256"] == signer_digest)
    revoked = policy["revoked"]
    require(isinstance(revoked,list) and all(isinstance(k,str) and re.fullmatch("[0-9a-f]{16}", k)
                                            for k in revoked))
    require(sorted(set(revoked)) == revoked and not {reviewer,signer}.intersection(revoked))
    return sha(raw), policy["expires"]


def daily_binding(a, req):
    """Replay a complete, separately pinned campaign and its acceptance limits at both signing stations."""
    import daily_assess
    import journal
    gnu="x86_64-unknown-linux-gnu"
    require(getattr(a,"daily_run",None) and getattr(a,"daily_key_sha256",None))
    archive=a.candidate if a.target==gnu else getattr(a,"linux_candidate",None)
    require(archive is not None)
    raw=q.read(archive,128*1024**2)
    require(sha(raw)==req["targets"][gnu])
    binary=unpack(raw,gnu)[1]["binary_sha256"]
    journal_record,report=journal.reconcile(a.daily_run,a.daily_key_sha256,1440,a.verifier,binary)
    require(report["daily_profile"] is True and report["admission"] is False)
    require(report["signer"] not in (trust(a.approver)[0],trust(a.pubkey)[0]))
    # The run must have committed to the limits in this reviewed checkout before its first interval.
    decision=daily_assess.assess(a.daily_run,a.daily_key_sha256,1440,a.verifier)
    require(decision["accepted"] is True)
    require(decision["criteria_sha256"]==sha((ROOT/"ops/acceptance.json").read_bytes()))
    return dict(journal.bind(1440,a.daily_key_sha256,binary,journal_record["head_sha256"],report["set_sha256"]),
                criteria_sha256=decision["criteria_sha256"])


def checked_context(a, now, *, lab=False):
    policy_digest, expiry = authority(a, int(time.time()))
    source = q.identity(a.repository, a.commit, a.run, a.attempt)
    raw = q.read(a.qualification, 100*1024**2)
    require(sha(raw) == a.qualification_sha256)
    req = q.verify(raw, source, a.verifier, lab=lab)
    data = q.read(a.candidate, 128*1024**2)
    require(sha(data) == req["targets"][a.target] == a.approved_sha256)
    unpack(data, a.target)
    reviewer, reviewer_digest = trust(a.approver)
    signer, signer_digest = trust(a.pubkey)
    require(reviewer != signer)
    return dict(daily=None if lab else daily_binding(a,req),schema="pgchangeproof.approval/1", scope=req["scope"], source=source,
                version=VERSION, target=a.target, candidate_sha256=a.approved_sha256,
                qualification_sha256=sha(raw), decision_sha256=req["decision_sha256"],
                approver_sha256=reviewer_digest, release_key_sha256=signer_digest,
                authority_sha256=policy_digest, issued=now, expires=min(now+86400, expiry))


def attest_approval(a, directory):
    path = directory/"approval.json"
    result = subprocess.run([a.verifier, "verify-file", "--pubkey", a.approver,
                             "--file", path, "--sig", directory/"approval.json.sig"],
                            capture_output=True, timeout=30, check=True)
    require(json.loads(result.stdout)["key_id"] == trust(a.approver)[0])


def _approve(a, *, lab=False):
    require(not a.approval.exists() and not a.approval.is_symlink())
    private(a.key)
    doc = checked_context(a, int(time.time()), lab=lab)
    a.approval.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=a.approval.parent) as td:
        area = Path(td)
        if not lab:
            # Pin the immutable copies independently of the original download locations.
            for name, path, digest in [("candidate.zip", a.candidate, a.approved_sha256),
                                        ("qualification.zip", a.qualification, a.qualification_sha256)]:
                data = q.read(path, 128*1024**2)
                require(sha(data) == digest)
                (area/name).write_bytes(data)
                check_gh(area/name, doc["source"])
        require(authority(a, int(time.time()))[0] == doc["authority_sha256"])
        require(int(time.time()) < doc["expires"])
        out = area/"review"
        out.mkdir(mode=0o700)
        (out/"approval.json").write_bytes(q.canonical(doc))
        subprocess.run([a.verifier, "sign", "--key", a.key, "--file", out/"approval.json",
                        "--out", out/"approval.json.sig"], capture_output=True, timeout=30, check=True)
        attest_approval(a, out)
        require(not a.approval.exists() and not a.approval.is_symlink())
        out.rename(a.approval)
    return dict(status="approved", scope=doc["scope"], expires=doc["expires"], target=a.target)


def _promote(a, *, lab=False):
    private(a.key)
    require(not a.approval.is_symlink() and {p.name for p in a.approval.iterdir()} ==
            {"approval.json","approval.json.sig"})
    with tempfile.TemporaryDirectory() as td:
        folder = Path(td)
        for name in ("approval.json","approval.json.sig"):
            (folder/name).write_bytes(q.read(a.approval/name, 8192))
        attest_approval(a, folder)
        raw = (folder/"approval.json").read_bytes()
        issued = json.loads(raw)["issued"]
        require(type(issued) is int and issued <= int(time.time()) < issued+86400)
        doc = checked_context(a, issued, lab=lab)
        require(raw == q.canonical(doc))
        require(sha(q.read(a.pubkey, 8192)) == doc["release_key_sha256"])
        return _sign_payload(a, doc)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    commands = ap.add_subparsers(dest="op", required=True)
    policy = commands.add_parser("prepare-authority")
    for field in ("authority","approver","pubkey"):
        policy.add_argument("--"+field, type=Path, required=True)
    policy.add_argument("--repository", required=True)
    policy.add_argument("--target", choices=TARGETS, required=True)
    policy.add_argument("--hours", type=int, default=24)
    policy.add_argument("--revoke", action="append", default=[])
    for op in ("approve","promote"):
        cmd = commands.add_parser(op)
        for option in ("authority","candidate","key","pubkey","verifier","qualification","approval","approver"):
            cmd.add_argument("--"+option, type=Path, required=True)
        for option in ("authority-sha256","repository","commit","run","attempt","approved-sha256","qualification-sha256"):
            cmd.add_argument("--"+option, required=True)
        cmd.add_argument("--daily-run",type=Path,required=True)
        cmd.add_argument("--daily-key-sha256",required=True)
        cmd.add_argument("--linux-candidate",type=Path)
        cmd.add_argument("--target", choices=TARGETS, required=True)
        if op == "promote":
            cmd.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    try:
        operation = {"prepare-authority": prepare_authority, "approve": _approve, "promote": _promote}
        print(json.dumps(operation[a.op](a)))
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError, zipfile.BadZipFile):
        sys.exit("Release rejected. Check approvals, source identity, provenance, inputs and signer.")


if __name__ == "__main__":
    main()
