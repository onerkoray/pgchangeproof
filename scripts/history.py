"""Build and verify signed, privacy-reduced snapshots of pinned CI decisions."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "pgchangeproof.history/1"
LIMIT = 1024 * 1024
MAJORS = ["16", "17", "18"]
EVENTS = ("pull_request", "merge_group", "workflow_dispatch")
VERDICTS = ("pass", "fail", "inconclusive")


def require(condition):
    if not condition:
        raise ValueError("Invalid history input")


def digest(raw):
    return sha256(raw).hexdigest()


def canonical(obj):
    return (json.dumps(obj, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")


def read(path, limit=LIMIT):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size <= limit)
    data = path.read_bytes()
    require(0 < len(data) <= limit)
    return data


def unique(pairs):
    obj = dict(pairs)
    require(len(pairs) == len(obj))
    return obj


def parse(raw):
    return json.loads(raw, object_pairs_hook=unique)


def matches(pattern, value):
    return isinstance(value, str) and re.fullmatch(pattern, value, re.ASCII)


def project_row(raw, expected, project, repository):
    """The caller authenticates the digest through the reviewed workflow."""
    require(digest(raw) == expected)
    d = parse(raw)
    require(d["schema"] == "pgchangeproof.gate/1" and d["runtime"] == "docker")
    require(d["repository"] == repository and matches(r"[\w.-]+/[\w.-]+", repository))
    require(d["allow"] is (d["verdict"] == "pass") and d["verdict"] in VERDICTS)
    trigger = d["trigger"]
    require(set(trigger) == {"event","change","head"} and trigger["event"] in EVENTS)
    for value in (d["commit"], d["base"], trigger["head"]):
        require(matches("[0-9a-f]{40}", value))
    if trigger["event"] == "pull_request":
        require(type(trigger["change"]) is int and trigger["change"] > 0)
    else:
        require(trigger["change"] is None and trigger["head"] == d["commit"])
        if trigger["event"] == "workflow_dispatch":
            require(d["base"] == d["commit"])
    require("--require-current-engine" in d["controls"] and "--require-pg18" in d["controls"])
    risks, states = [], []
    for pg, version, receipt in zip(MAJORS, d["versions"], d["receipts"], strict=True):
        require(receipt["pg"] == pg and version["postgres"].split(".")[0] == pg)
        require(receipt["schema"] == "pgchangeproof.delivery/2")
        for field in ("repository","commit","base","run","attempt","trigger","policy_sha256","controls"):
            require(receipt[field] == d[field])
        for field in ("archive_sha256","manifest_sha256"):
            require(matches("[a-f0-9]{64}", receipt[field]) and receipt[field] == version[field])
        risks.append(version["analysis"]["risk"]["score"])
        states.append(version["effective"])
    return dict(project=project, origin=digest(repository.lower().encode()), run=d["run"],
                attempt=d["attempt"], event=trigger["event"], decision=expected, verdict=d["verdict"],
                policy=d["policy_sha256"], migration=d["input_sha256"], risks=risks, states=states)


def validate(snapshot):
    require(set(snapshot) == {"schema","records"} and snapshot["schema"] == SCHEMA)
    rows = snapshot["records"]
    require(type(rows) is list and 1 <= len(rows) <= 1000)
    origins, aliases, latest, seen = {}, {}, {}, set()
    for row in rows:
        require(set(row) == {"project","origin","run","attempt","event","decision","verdict",
                             "policy","migration","risks","states"})
        name, origin = row["project"], row["origin"]
        require(matches("[a-z][a-z0-9-]{0,31}", name))
        require(all(matches("[0-9a-f]{64}", row[k]) for k in ("origin","decision","policy","migration")))
        require(origins.setdefault(name, origin) == origin and aliases.setdefault(origin, name) == name)
        require(row["event"] in EVENTS and row["verdict"] in VERDICTS)
        require(matches("[1-9][0-9]{0,19}",row["run"]) and matches("[1-9][0-9]{0,8}",row["attempt"]))
        require(isinstance(row["risks"],list) and len(row["risks"]) == 3 and
                all(type(n) is int and 0 <= n <= 100 for n in row["risks"]))
        require(isinstance(row["states"],list) and len(row["states"]) == 3 and
                all(s in VERDICTS for s in row["states"]))
        require(row["verdict"] != "pass" or all(s == "pass" for s in row["states"]))
        order = int(row["run"]), int(row["attempt"])
        require(order > latest.get(name,(0,0)) and row["decision"] not in seen)
        latest[name] = order
        seen.add(row["decision"])
    return snapshot


def call(cli, *args):
    return subprocess.run([cli,*args], check=True, timeout=45, capture_output=True)


def verified(folder, pin, cli, pub):
    require(not folder.is_symlink() and folder.is_dir())
    raw = read(folder/"history.json")
    sig = read(folder/"history.json.sig",8192)
    require(digest(raw) == pin)
    with tempfile.TemporaryDirectory() as tmp:
        payload = Path(tmp)/"history.json"
        signature = Path(tmp)/"history.json.sig"
        payload.write_bytes(raw)
        signature.write_bytes(sig)
        call(cli, "verify-file", "--file", payload, "--sig", signature, "--pubkey", pub)
    doc = validate(parse(raw))
    require(raw == canonical(doc))
    return doc


def append(a):
    require(bool(a.previous) == bool(a.previous_sha256))
    require(not a.out.exists() and not a.out.is_symlink())
    require(a.key.is_file() and not a.key.is_symlink() and not a.key.resolve().is_relative_to(ROOT))
    require(a.key.stat().st_mode & 0o077 == 0)
    snapshot = (verified(a.previous,a.previous_sha256,a.verifier,a.pubkey)
                if a.previous else {"schema": SCHEMA, "records": []})
    row = project_row(read(a.decision,8*LIMIT),a.sha256,a.project,a.repository)
    snapshot["records"].append(row)
    raw = canonical(validate(snapshot))
    a.out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=a.out.parent) as td:
        staging = Path(td)/"snapshot"
        staging.mkdir(mode=0o700)
        payload = staging/"history.json"
        payload.write_bytes(raw)
        call(a.verifier,"sign","--key",a.key,"--file",payload,"--out",staging/"history.json.sig")
        verified(staging,digest(raw),a.verifier,a.pubkey)
        require(not a.out.exists() and not a.out.is_symlink())
        staging.rename(a.out)
    return snapshot


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="op",required=True)
    for op in ("append","verify"):
        cmd = sub.add_parser(op)
        for name in ("verifier","pubkey"):
            cmd.add_argument("--"+name,required=True,type=Path)
        cmd.add_argument("--sha256",required=True)
        if op == "append":
            for name in ("key","decision","out"):
                cmd.add_argument("--"+name,required=True,type=Path)
            cmd.add_argument("--previous",type=Path)
            cmd.add_argument("--previous-sha256")
            cmd.add_argument("--project",required=True)
            cmd.add_argument("--repository",required=True)
        else:
            cmd.add_argument("--snapshot",type=Path,required=True)
    a = parser.parse_args()
    try:
        doc = append(a) if a.op == "append" else verified(a.snapshot,a.sha256,a.verifier,a.pubkey)
        print(json.dumps(dict(records=len(doc["records"]),sha256=digest(canonical(doc)))))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError, subprocess.SubprocessError):
        parser.exit(3, "History validation failed. No snapshot published.\n")


if __name__ == "__main__":
    main()
