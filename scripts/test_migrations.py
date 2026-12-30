"""Validate M2 against the CLI, independent plans, expected snapshots and pinned evidence."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
PLANS = ROOT / "examples/ledger"
# C committed, R rolled back, F statement error, S skipped.
STATES = dict(C="committed", R="rolled_back", F="failed", S="skipped")
CASES = {
    "safe": ("CC", None, None),
    "concurrent": ("CCC", None, None),
    "rollback": ("RRFS", "23502", [True] * 5),
    "partial": ("CRFS", "23502", [False, True, True, True, False]),
    "autocommit_error": ("CFS", "23502", [False, True, True, True, False]),
    "deferred": ("RR", "23505", [True] * 5),
    "timeout": ("RFS", "57014", [True] * 4),
    "syntax_error": ("RFS", "42601", [True] * 4),
    "index_error": ("FS", "23505", [True, True, True, False, False]),
}

def read(path):
    return json.loads(path.read_bytes())

def check_evidence(pg, name, folder, image=None, native=False):
    plan = read(PLANS / (name + ".json"))
    states, code, expected = CASES[name]
    e = read(folder / "observations.json")
    report = read(folder / "report.json")
    # Bind the filenames presented in the report to the exact fixture and plan bytes.
    parts=[name+".json",plan["fixture"],plan["probe"],*plan["migration"]]
    parts.extend(c["file"] for c in plan["contracts"])
    parts.extend(c["after_file"] for c in plan["contracts"] if "after_file" in c)
    hashes="".join(hashlib.sha256((PLANS/f).read_bytes()).hexdigest() for f in parts)
    assert e["input_sha256"] == hashlib.sha256(hashes.encode("ascii")).hexdigest()
    assert [c["id"] for c in e["contracts"]] == [c["id"] for c in plan["contracts"]]
    assert e["postgres"].split(".")[0] == pg
    assert e["schema"] == "pgchangeproof.observations/1"
    assert e["migration_sqlstate"] == code
    assert report["verdict"] == ("pass" if code is None else "fail")
    checks = {c["rule"]: c["status"] for c in report["checks"]}
    assert checks["fresh_restore"] == "pass"
    assert checks["execution"] == checks["migration"] == report["verdict"]
    j = e["journal"]
    assert len(j["steps"]) == len(states) == len(plan["migration"])
    assert j["execution"] == plan.get("execution", {
        "modes": ["transaction"]*len(states), "statement_timeout_ms":8000, "lock_timeout_ms":3000})
    for n, (step, state) in enumerate(zip(j["steps"], states), 1):
        assert step["ordinal"] == n and step["state"] == STATES[state]
        assert (step["elapsed_us"] is None) == (state == "S")
    if code:
        commit = name == "deferred"
        assert j["failure"] == dict(phase="commit" if commit else "statement",
                                    at=len(states) if commit else states.index("F")+1, sqlstate=code)
        snapshot = j["recheck"]
        assert snapshot["assertions"] == expected
        diff = snapshot["protected_rows"]
        assert diff["compared"] and diff["same_columns"]
        assert diff["source_rows"] == diff["target_rows"] == 1000
        assert diff["missing"] == diff["added"] == 0
        assert diff["changed"] == int(name in ("partial","autocommit_error"))
        if name == "timeout":
            assert j["steps"][1]["elapsed_us"] >= 700000
    else:
        assert j["failure"] is None and j["recheck"] is None
        assert all(c["after"] is True for c in e["contracts"])
    if not native:
        rt=e["runtime"]
        assert rt["network"]=="none" and rt["read_only"] and rt["cleanup_confirmed"]
        assert (rt["cgroup_cpu"],rt["cgroup_memory"],rt["cgroup_pids"]) == ("200000 100000",1073741824,96)
        if image:
            assert rt["image_id"] == image
            out = subprocess.check_output(["docker","--host","unix:///var/run/docker.sock",
                  "ps","-aq","--filter","label=org.pgchangeproof.run="+rt["run_id"]])
            assert not out.strip()
    for file in folder.iterdir():
        assert all(s not in file.read_bytes() for s in
                   (b"postgres://", b"pg_sleep", b"ALTER TABLE", b"UPDATE public", b"127.0.0.1", b"SELECT ", b"PASSWORD"))
    print(pg,name,states,code or "OK","verified",flush=True)

def main():
    if not __debug__:
        raise RuntimeError("Use Python with assertions enabled")
    parser=argparse.ArgumentParser()
    parser.add_argument("--binary", type=Path, default=ROOT/"bin/pgchangeproof")
    parser.add_argument("--pg", choices=["16","17","18"], required=True)
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument("--image", help="Run new Docker workers")
    mode.add_argument("--native", action="store_true",help="Explicit local PostgreSQL testing only")
    parser.add_argument("--record",type=Path)
    parser.add_argument("--native-evidence",action="store_true",help="Verify the supplied native snapshots offline")
    args=parser.parse_args()
    exe=args.binary.resolve()
    def call(rc,*values):
        result=subprocess.run([exe,*values],capture_output=True,text=True,timeout=500)
        assert result.returncode==rc,(values,rc,result.returncode,result.stderr)
        return result.stdout
    live=args.image or args.native
    if args.pg=="18" and not (live or args.native_evidence): parser.error("Use --native-evidence or matrix_110.py for PostgreSQL 18")
    if args.native_evidence and live: parser.error("Select one mode")
    if args.record and (not live or args.record.exists()):
        parser.error("Recording needs a new path and an explicit live mode")
    with TemporaryDirectory() as d:
        base=Path(d)
        dest=base/"runs" if live else ROOT/"migrations"/(("native" if args.native_evidence else "pg")+args.pg)
        pins={} if live else read(dest/"pins.json")
        call(2,"check","--plan",PLANS/"client_error.json")
        bad=base/"invalid"
        shutil.copytree(PLANS,bad)
        for op in ({"modes":[]},{"statement_timeout_ms":0},{"lock_timeout_ms":9000},{"unexpected":1}):
            plan=read(PLANS/"rollback.json")
            plan["execution"].update(op)
            path=bad/"bad.json"
            path.write_text(json.dumps(plan))
            call(2,"check","--plan",path)
        for name,(_,code,_) in CASES.items():
            plan=PLANS/(name+".json")
            call(0,"check","--plan",plan)
            folder=dest/name
            if live:
                cmd=["run"] if args.native else ["docker","--pg",args.pg,"--image",args.image]
                result=json.loads(call(int(code is not None),*cmd,"--plan",plan,"--out",folder))
                pins[name]=result["manifest_sha256"]
            call(0,"verify","--bundle",folder,"--sha256",pins[name])
            check_evidence(args.pg,name,folder,args.image,args.native or args.native_evidence)
        assert set(pins)==set(CASES)
        # A contradictory history must fail even if the observations hash is updated.
        tamper=base/"tamper"
        shutil.copytree(dest/"partial",tamper)
        for index,invalid in [(0,"rolled_back"),(2,"committed"),(3,"committed")]:
            raw=read(dest/"partial/observations.json")
            raw["journal"]["steps"][index]["state"]=invalid
            obs=tamper/"observations.json"
            obs.write_text(json.dumps(raw,indent=2,ensure_ascii=False))
            m=read(dest/"partial/manifest.json")
            m["files"][obs.name]=hashlib.sha256(obs.read_bytes()).hexdigest()
            (tamper/"manifest.json").write_text(json.dumps(m,indent=2))
            call(3,"verify","--bundle",tamper)
        if args.record:
            (dest/"pins.json").write_text(json.dumps(pins,indent=2)+"\n")
            shutil.copytree(dest,args.record)

if __name__=="__main__":
    main()
