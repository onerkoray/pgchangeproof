"""Rehearse separated release custody with disposable keys, distinct accounts and an isolated signer.

The drill needs root on a disposable Linux host. It never contacts GitHub. A local stand-in replaces the
provenance query and two placeholder archives replace the Windows and macOS candidates. The result is a
laboratory record. It cannot approve or publish a release.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/"scripts"), str(ROOT/"ci")]
from release_info import VERSION

GNU = "x86_64-unknown-linux-gnu"
ROLES = dict(producer=61001, approver=61002, signer=61003, consumer=61004)
STANDIN = """#!/usr/bin/python3
import json, os, sys
need = {"--repo":"example/project","--source-ref":"refs/tags/v%s","--source-digest":"1"*40,
        "--signer-workflow":"example/project/.github/workflows/release.yml"}
args = sys.argv[1:]
ok = args[:2] == ["attestation","verify"] and "--deny-self-hosted-runners" in args
ok = ok and all(args[args.index(k)+1] == v for k,v in need.items() if k in args) and set(need) <= set(args)
sys.exit(0 if ok and not os.path.exists(%r) else 1)
"""
CALL = """import argparse, json, sys
from pathlib import Path
sys.path[:0] = [sys.argv[1]+"/scripts", sys.argv[1]+"/ci"]
import promote
data = json.loads(sys.argv[3])
paths = {"authority","candidate","key","pubkey","verifier","qualification","approval","approver","out","daily_run","linux_candidate"}
args = argparse.Namespace(**{k: Path(v) if k in paths and v else v for k,v in data.items()})
print(json.dumps(getattr(promote, sys.argv[2])(args, lab=args.lab)))
"""


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class Drill:
    def __init__(self, base, cli, daily, pin):
        self.base, self.cli, self.steps = base, cli, []
        self.daily, self.pin, self.lab = daily, pin, daily is None
        base.chmod(0o755)
        self.checkout = base/"checkout"
        shutil.copytree(ROOT, self.checkout, ignore=shutil.ignore_patterns("target",".git","__pycache__","runs"))
        for path in [self.checkout, *self.checkout.rglob("*")]:
            path.chmod(0o755 if path.is_dir() or os.access(path, os.X_OK) else 0o644)
        self.shared = base/"transfer"
        self.shared.mkdir()
        self.shared.chmod(0o755)
        self.homes = {}
        for role, uid in ROLES.items():
            home = base/role
            home.mkdir(mode=0o700)
            os.chown(home, uid, uid)
            self.homes[role] = home
        self.outage = base/"attestation-outage"
        tools = base/"tools"
        tools.mkdir()
        tools.chmod(0o755)
        (tools/"gh").write_text(STANDIN % (VERSION, str(self.outage)))
        (tools/"gh").chmod(0o755)
        self.verifier = tools/"pgchangeproof"
        shutil.copyfile(cli, self.verifier)
        self.verifier.chmod(0o755)
        self.tools = tools

    def run(self, role, command, offline=False):
        """Run one command as one custody role. The signer gets a new network namespace without interfaces."""
        uid = ROLES[role]
        path = "/usr/sbin:/usr/bin:/sbin:/bin" if offline else f"{self.tools}:/usr/sbin:/usr/bin:/sbin:/bin"
        env = dict(PATH=path, HOME=str(self.homes[role]), TMPDIR=str(self.homes[role]), LANG="C.UTF-8",
                   PYTHONDONTWRITEBYTECODE="1")
        prefix = ["setpriv", f"--reuid={uid}", f"--regid={uid}", "--clear-groups", "--no-new-privs"]
        if offline:
            prefix = ["unshare", "--net", *prefix]
        return subprocess.run([*prefix, *map(str, command)], env=env, cwd=self.homes[role],
                              capture_output=True, text=True, timeout=600)

    def step(self, name, role, command, expected=True, offline=False):
        result = self.run(role, command, offline)
        ok = (result.returncode == 0) is expected
        if not expected and command[1:3] == ["-I","-c"] and CALL in command:
            # A typing or permission error is a broken drill, never a refusal.
            ok = ok and result.stderr.strip().splitlines()[-1].split(":")[0] in ("ValueError","subprocess.CalledProcessError")
        self.steps.append(dict(step=name, role=role, offline=offline,
                               outcome="completed" if result.returncode == 0 else "rejected", expected=ok))
        print(f"[{'PASS' if ok else 'FAIL'}] {name}", file=sys.stderr, flush=True)
        if not ok:
            raise RuntimeError(name+"\n"+result.stdout[-1500:]+result.stderr[-3000:])
        return result.stdout

    def call(self, name, role, op, args, expected=True, offline=False):
        data = {k: str(v) if isinstance(v, Path) else v for k,v in args.items()}
        return self.step(name, role, [sys.executable,"-I","-c",CALL,self.checkout,op,json.dumps(data)],
                         expected, offline)

    def keys(self, role, label):
        key, pub = self.homes[role]/(label+".key"), self.homes[role]/(label+".pub")
        self.step(f"{role} creates {label}", role, [self.verifier,"keygen","--secret",key,"--public",pub,"--label",label])
        shared = self.shared/pub.name
        shutil.copyfile(pub, shared)
        shared.chmod(0o644)
        return key, shared, json.loads(shared.read_bytes())["key_id"]


def candidate_set(drill):
    """Build the real Linux candidate and a qualification bundle from recorded Docker receipts."""
    import qualification as q
    from candidate import package
    from matrix_240 import MAJORS, STORE
    work = drill.base/"build"
    received, candidates = work/"received", work/"candidates"
    for major in MAJORS:
        folder = received/("pg"+major)
        folder.mkdir(parents=True)
        for name in ("manifest.sha256","evidence.pcpe"):
            shutil.copyfile(STORE/("docker"+major)/"accepted"/name, folder/name)
    candidates.mkdir()
    built = package(GNU, drill.cli, candidates/f"candidate-{GNU}-1")
    if not drill.lab:
        for target in q.TARGETS:
            if target != GNU:
                folder = candidates/f"candidate-{target}-1"
                folder.mkdir()
                with zipfile.ZipFile(folder/f"pgchangeproof-v{VERSION}-{target}.zip","w") as z:
                    z.writestr("placeholder.txt", target)
        # The checkout used by both stations carries the same ordered SQL as the recorded rehearsals.
        shutil.rmtree(drill.checkout/"changes")
        shutil.copytree(ROOT/"examples/qualification/accepted/changes", drill.checkout/"changes")
    origin = q.identity("example/project","1"*40,"51","1")
    bundle = drill.shared/"qualification.zip"
    code = "import sys;sys.path[:0]=[sys.argv[1]+'/ci',sys.argv[1]+'/scripts'];import qualification as q;from pathlib import Path;" \
           "q.build(Path(sys.argv[2]),Path(sys.argv[3]),q.identity('example/project','1'*40,'51','1'),Path(sys.argv[4]),Path(sys.argv[5]),lab=sys.argv[6]=='1')"
    subprocess.run([sys.executable,"-I","-c",code,drill.checkout,received,candidates,drill.verifier,bundle,
                    "1" if drill.lab else "0"], check=True, capture_output=True, timeout=600)
    candidate = drill.shared/built.name
    shutil.copyfile(built, candidate)
    for path in (bundle, candidate):
        path.chmod(0o644)
    return candidate, bundle, origin


def execute(cli, daily=None, pin=None, base=None):
    with tempfile.TemporaryDirectory(dir=base) as temp:
        drill = Drill(Path(temp), cli, daily, pin)
        candidate, bundle, origin = candidate_set(drill)
        day = None
        if daily:
            day = drill.shared/"daily"
            shutil.copytree(daily, day)
            for path in [day, *day.rglob("*")]:
                path.chmod(0o755 if path.is_dir() else 0o644)
        producer, producer_pub, producer_id = drill.keys("producer","evidence-producer")
        reviewer, reviewer_pub, reviewer_id = drill.keys("approver","release-approver")
        signer, signer_pub, signer_id = drill.keys("signer","release-signer-1")
        for role in ROLES:
            for owner, key in (("producer",producer),("approver",reviewer),("signer",signer)):
                if role != owner:
                    drill.step(f"{role} cannot read the {owner} key", role, ["cat",key], False)
        drill.step("signer has no network interface", "signer",
                   [sys.executable,"-I","-c","import socket,sys;s=[n for _,n in socket.if_nameindex()];sys.exit(s!=['lo'])"],
                   offline=True)
        drill.step("signer cannot open a connection", "signer",
                   [sys.executable,"-I","-c","import socket;socket.create_connection(('192.0.2.1',443),2)"], False, True)

        def authority(name, pub, *extra):
            path = drill.homes["approver"]/(name+".json")
            out = drill.step(f"approver prepares policy {name}", "approver",
                [sys.executable,"-I",drill.checkout/"scripts/promote.py","prepare-authority","--repository","example/project",
                 "--target",GNU,"--approver",reviewer_pub,"--pubkey",pub,"--authority",path,"--hours","8",*extra])
            shared = drill.shared/path.name
            shutil.copyfile(path, shared)
            shared.chmod(0o644)
            return shared, json.loads(out)["authority_sha256"]

        policy, policy_pin = authority("authority-1", signer_pub)
        common = dict(lab=drill.lab, repository=origin["repository"], commit=origin["commit"], run=origin["run"],
                      attempt="1", target=GNU, candidate=candidate, approved_sha256=sha(candidate),
                      qualification=bundle, qualification_sha256=sha(bundle), verifier=drill.verifier,
                      approver=reviewer_pub, pubkey=signer_pub, authority=policy, authority_sha256=policy_pin,
                      daily_run=day, daily_key_sha256=pin, linux_candidate=candidate)
        home, office = drill.homes["signer"], drill.homes["approver"]
        approve = dict(common, key=reviewer, approval=office/"approval-1")

        def transfer(name):
            shared = drill.shared/name
            shutil.copytree(office/name, shared)
            shared.chmod(0o755)
            for path in shared.iterdir():
                path.chmod(0o644)
            return shared

        # Refusals before the first approval
        damaged = drill.shared/"damaged.zip"
        raw = bytearray(candidate.read_bytes())
        raw[len(raw)//2] ^= 1
        damaged.write_bytes(raw)
        damaged.chmod(0o644)
        drill.call("altered candidate is refused", "approver", "_approve", dict(approve, candidate=damaged), False)
        drill.call("altered candidate with its own digest is refused", "approver", "_approve",
                   dict(approve, candidate=damaged, approved_sha256=sha(damaged)), False)
        drill.call("other commit is refused", "approver", "_approve", dict(approve, commit="2"*40), False)
        drill.call("other target is refused", "approver", "_approve", dict(approve, target="aarch64-apple-darwin"), False)
        drill.call("unpinned policy is refused", "approver", "_approve", dict(approve, authority_sha256="0"*64), False)
        drill.call("approver cannot also be the signer", "approver", "_approve", dict(approve, pubkey=reviewer_pub), False)
        if not drill.lab:
            drill.call("unpinned campaign is refused", "approver", "_approve", dict(approve, daily_key_sha256="0"*64), False)
            drill.outage.touch()
            drill.call("missing provenance is refused", "approver", "_approve", approve, False)
            drill.outage.unlink()
        drill.call("approver authorizes the candidate", "approver", "_approve", approve)
        approval = transfer("approval-1")

        # Signing on the isolated station
        promote = dict(common, key=signer, approval=approval, out=home/"release-1")
        forged = drill.shared/"forged"
        shutil.copytree(approval, forged)
        body = json.loads((forged/"approval.json").read_bytes())
        body["expires"] += 3600
        (forged/"approval.json").write_bytes((json.dumps(body,sort_keys=True,separators=(",",":"))+"\n").encode())
        drill.call("edited approval is refused", "signer", "_promote", dict(promote, approval=forged), False, True)
        copied = home/"producer.key"
        shutil.copyfile(producer, copied)
        os.chown(copied, ROLES["signer"], ROLES["signer"])
        copied.chmod(0o600)
        drill.call("producer key cannot sign a release", "signer", "_promote", dict(promote, key=copied), False, True)
        copied.unlink()
        drill.call("offline signer issues release 1", "signer", "_promote", promote, True, True)
        drill.call("existing release is preserved", "signer", "_promote", promote, False, True)

        def publish(name):
            shared = drill.shared/name
            shutil.copytree(home/name, shared)
            shared.chmod(0o755)
            for path in shared.iterdir():
                path.chmod(0o644)
            return shared

        first = publish("release-1")
        prefix = drill.homes["consumer"]/"bin"

        def install(name, release, trust, expected=True, version=VERSION):
            drill.step(name, "consumer", [sys.executable,"-I",drill.checkout/"scripts/install.py","--from",release,
                       "--prefix",prefix,"--pubkey",trust,"--verifier",drill.verifier,"--version",version], expected)

        install("consumer installs release 1", first, signer_pub)
        install("wrong version is refused", first, signer_pub, False, "2.3.0")
        install("approver key cannot verify a release", first, reviewer_pub, False)
        altered = drill.shared/"altered-release"
        shutil.copytree(first, altered)
        notes = altered/"CHANGELOG.md"
        notes.write_bytes(notes.read_bytes()+b"\n")
        install("altered package is refused", altered, signer_pub, False)

        # Rotation: overlap, new policy, new approval, then revocation of the first signer
        second, second_pub, second_id = drill.keys("signer","release-signer-2")
        rings = {}
        for name, revoked in (("overlap",[]),("retired",["--revoke",signer_id])):
            made = drill.homes["approver"]/(name+".json")
            drill.step(f"approver builds the {name} keyring", "approver",
                       [drill.verifier,"keyring","--out",made,"--add",signer_pub,"--add",second_pub,*revoked])
            rings[name] = drill.shared/made.name
            shutil.copyfile(made, rings[name])
            rings[name].chmod(0o644)
        policy2, pin2 = authority("authority-2", second_pub, "--revoke", signer_id)
        rotated = dict(common, authority=policy2, authority_sha256=pin2, pubkey=second_pub)
        drill.call("old approval is refused under the new policy", "signer", "_promote",
                   dict(rotated, key=second, approval=approval, out=home/"release-2"), False, True)
        drill.step("policy cannot name a revoked signer", "approver",
                   [sys.executable,"-I",drill.checkout/"scripts/promote.py","prepare-authority","--repository","example/project",
                    "--target",GNU,"--approver",reviewer_pub,"--pubkey",signer_pub,"--authority",office/"bad.json",
                    "--revoke",signer_id], False)
        drill.call("approver authorizes the rotated signer", "approver", "_approve",
                   dict(rotated, key=reviewer, approval=office/"approval-2"))
        fresh = transfer("approval-2")
        drill.call("retired signer is refused", "signer", "_promote",
                   dict(rotated, key=signer, approval=fresh, out=home/"release-2"), False, True)
        drill.call("offline signer issues release 2", "signer", "_promote",
                   dict(rotated, key=second, approval=fresh, out=home/"release-2"), True, True)
        latest = publish("release-2")
        install("overlap keyring accepts release 2", latest, rings["overlap"])
        install("overlap keyring rolls back to release 1", first, rings["overlap"])
        install("retired keyring accepts release 2", latest, rings["retired"])
        install("retired keyring refuses release 1", first, rings["retired"], False)
        installed = sha(prefix/"pgchangeproof")
        if installed != sha(cli):
            raise RuntimeError("Installed executable differs")
        leaked = [path for path in drill.shared.rglob("*") if path.is_file() and b"secret-key/1" in path.read_bytes()[:4096]]
        if leaked:
            raise RuntimeError("A private key reached the transfer area")
        return dict(schema="pgchangeproof.station-drill/1", version=VERSION,
                    path="laboratory" if drill.lab else "production-code-with-simulated-provenance",
                    production_signature=False, hosted_provenance=False, separate_machines=False,
                    placeholder_candidates=[] if drill.lab else ["aarch64-apple-darwin","x86_64-pc-windows-msvc"],
                    binary_sha256=installed, distinct_accounts=len(ROLES), steps=drill.steps,
                    accepted=all(s["expected"] for s in drill.steps))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--daily-run", type=Path, help="Use the production code path with a complete campaign")
    parser.add_argument("--daily-key-sha256")
    parser.add_argument("--scratch", type=Path)
    a = parser.parse_args()
    if os.geteuid() != 0 or not sys.platform.startswith("linux") or bool(a.daily_run) != bool(a.daily_key_sha256):
        parser.error("Run as root on a disposable Linux host. Supply the daily run and its pin together.")
    os.umask(0o022)
    # Packaging tests write to standard output. Keep that stream for the record alone.
    record = os.dup(1)
    os.dup2(2, 1)
    result = execute(a.binary.resolve(), a.daily_run, a.daily_key_sha256, a.scratch)
    with os.fdopen(record, "w") as out:
        out.write(json.dumps(result, indent=2, sort_keys=True)+"\n")
