"""M2 workload matrix and M3 offline admission tests. Python 3.10+, stdlib only."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
PLANS = ROOT / "examples/load"
DOCKER = {"clean":0, "blocked":1, "slower":1, "orphan":1}
NATIVE = {**DOCKER, "incomplete":3, "deadline":3, "timeout":1,
          "metadata":1, "small":3, "slower2":1, "slower3":1}

def read(path):
    return json.loads(path.read_bytes())

def plan_for(name):
    return PLANS / (name.rstrip("23") + ".json")

def p95(window,minimum):
    values=sorted(window["us"])
    return values[(95*len(values)+99)//100-1] if len(values)>=minimum else None

def invoke(exe,code,*args):
    p=subprocess.run([exe,*args],text=True,capture_output=True,timeout=500)
    assert p.returncode==code,(args,code,p.returncode,p.stderr)
    return p.stdout

def inspect(folder,name,pg,docker):
    e=read(folder/"observations.json")
    report=read(folder/"report.json")
    checks={c["rule"]:c["status"] for c in report["checks"]}
    assert e["schema"]=="pgchangeproof.observations/2" and e["postgres"].split(".")[0]==pg
    assert checks["migration"]==checks["fresh_restore"]==checks["protected_rows"]=="pass"
    load=e["workload"]
    assert load["clients"]==4 and load["seed"]==42
    assert [x["id"] for x in load["cases"]]==["primary","orders"]
    assert all(x["before"] and x["restored"] for x in e["contracts"])
    assert len(load["waits"])==4 and e["locks"]["polls"]>=2
    if docker:
        assert e["runtime"]["cleanup_confirmed"] and e["runtime"]["network"]=="none"
    else:
        assert "runtime" not in e
    for case in load["cases"]:
        for phase in ("baseline","during","post"):
            t=case[phase]
            w=t["window"]
            assert len(t["attempts"])==4 and t["duration_us"]>0
            assert sum(t["attempts"])==len(w["us"])+w["errors"]
            assert w["errors"]>=t["timeouts"]
            if phase!="during":
                assert sum(t["attempts"])+t["unissued"]==120
                if phase=="baseline" or name!="deadline":
                    assert t["attempts"]==[30]*4 and not w["errors"]
                else:
                    assert t["unissued"]>0 and w["truncated"]
            else:
                assert min(t["attempts"])>0
        b=p95(case["baseline"]["window"],e["policy"]["min_samples"])
        a=p95(case["post"]["window"],e["policy"]["min_samples"])
        limit=e["policy"]["max_regression_bps"]
        status="inconclusive" if not b or a is None or case["post"]["window"]["truncated"] else (
            "fail" if (a-b)*10000>b*limit else "pass")
        assert checks["regression."+case["id"]]==status
    if name=="blocked":
        assert e["locks"]["max_wait_us"]>100000 and checks["reader_wait"]=="fail"
        for x in load["waits"]:
            assert x["writer_polls"]>0 and x["relation"]=="accounts" and x["mode"]=="AccessShareLock"
    if name.startswith("slower"):
        assert checks["regression.orders"]==checks["workload.orders.post"]=="fail"
    if name=="timeout":
        assert load["cases"][0]["during"]["timeouts"]>0 and checks["workload.primary.during"]=="fail"
    if name=="incomplete":
        for suffix in ("rows","absent","wrong","missing","float"):
            assert checks["contract.invalid_"+suffix]=="inconclusive"
    if name=="metadata":
        assert checks["contract.currency"]==checks["contract.epoch"]=="fail"
    if name=="orphan":
        assert checks["contract.orphan_count"]==checks["contract.linked"]=="fail"
    if name=="small":
        assert checks["workload.primary.post"]==checks["regression.orders"]=="inconclusive"
    for f in folder.iterdir():
        assert all(s not in f.read_bytes() for s in
            [b"postgres://",b"127.0.0.1",b"SELECT ",b"pg_sleep",b"UPDATE public",b"2026-01-01T",b"EUR",b"GBP",b"backend_pid"])
    return e

def verify(exe,base,pg,docker):
    cases=DOCKER if docker else NATIVE
    pins=read(base/"pins.json")
    assert set(cases)==set(pins)
    def audit(name,code,plan=None,major=None,force=False):
        result=invoke(exe,code,"audit","--bundle",base/name,"--sha256",pins[name],"--pg",major or pg,
                      "--plan",plan or plan_for(name),*(["--require-docker"] if docker or force else []))
        return json.loads(result) if result else {}
    for name,code in cases.items():
        evidence=inspect(base/name,name,pg,docker)
        assert json.loads(invoke(exe,0,"verify","--bundle",base/name,"--sha256",pins[name]))["integrity"]=="valid"
        decision=audit(name,code)
        assert decision["input_match"] and decision["recorded_verdict"]=={0:"pass",1:"fail",3:"inconclusive"}[code]
        print(base.name,name,decision["recorded_verdict"],"verified",flush=True)
    assert not audit("clean",3,major="17" if pg=="16" else "16")
    assert not audit("clean",3,plan=plan_for("orphan"))
    if not docker:
        assert not audit("clean",3,force=True)
    with TemporaryDirectory() as d:
        tmp=Path(d)
        shutil.copytree(PLANS,tmp/"changed")
        with (tmp/"changed/primary.sql").open("a") as out:
            out.write("\n")
        assert not audit("clean",3,plan=tmp/"changed/clean.json")
        for change in ({"clients":0},{"poll_ms":0},{"seed":-1},{"extra":[{"id":"primary","file":"primary.sql"}]}):
            p=read(plan_for("clean"))
            p["workload"].update(change)
            path=tmp/"changed/bad.json"
            path.write_text(json.dumps(p))
            invoke(exe,2,"check","--plan",path)
        mutated=tmp/"mutated"
        shutil.copytree(base/"clean",mutated)
        obs=mutated/"observations.json"
        data=read(obs)
        data["workload"]["cases"][0]["post"]["attempts"][0]+=1
        obs.write_text(json.dumps(data,indent=2))
        m=read(mutated/"manifest.json")
        m["files"][obs.name]=hashlib.sha256(obs.read_bytes()).hexdigest()
        (mutated/"manifest.json").write_text(json.dumps(m,indent=2))
        invoke(exe,3,"verify","--bundle",mutated)

def main():
    if not __debug__:
        raise RuntimeError("Assertions must be enabled")
    p=argparse.ArgumentParser()
    p.add_argument("--binary",type=Path,default=ROOT/"bin/pgchangeproof")
    p.add_argument("--pg",choices=["16","17","18"],required=True)
    g=p.add_mutually_exclusive_group()
    g.add_argument("--image")
    g.add_argument("--native",action="store_true")
    p.add_argument("--record",type=Path)
    args=p.parse_args()
    if args.pg=="18" and not (args.native or args.image): p.error("Use matrix_110.py for the signed PostgreSQL 18 fixtures")
    exe=args.binary.resolve()
    if not (args.image or args.native):
        if args.record: p.error("Use --image or --native to record a live trial")
        for kind in ("native","docker"):
            verify(exe,ROOT/"workloads"/(kind+args.pg),args.pg,kind=="docker")
        return
    if args.record and args.record.exists(): p.error("Choose a new output directory")
    with TemporaryDirectory() as d:
        base=Path(d)/"record"
        cmd=["run"] if args.native else ["docker","--pg",args.pg,"--image",args.image]
        pins={}
        for name,code in (NATIVE if args.native else DOCKER).items():
            receipt=json.loads(invoke(exe,code,*cmd,"--plan",plan_for(name),"--out",base/name))
            pins[name]=receipt["manifest_sha256"]
        if args.native:
            invoke(exe,4,*cmd,"--plan",plan_for("precondition"),"--out",base/"precondition")
            assert not (base/"precondition").exists()
        (base/"pins.json").write_text(json.dumps(pins,indent=2)+"\n")
        verify(exe,base,args.pg,bool(args.image))
        if args.record:
            shutil.copytree(base,args.record)
if __name__=="__main__":
    main()
