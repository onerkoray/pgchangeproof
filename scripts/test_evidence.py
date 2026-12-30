"""Exercise the public CLI through its JSON and exit-code contracts."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT=Path(__file__).resolve().parents[1]
PLANS={"safe":("ledger",0),"partial":("ledger",1),"small":("load",3)}
VERDICTS={0:"pass",1:"fail",3:"inconclusive"}
CANARY="pcp_m3_private_example_7f95"
def plan(name):
    return ROOT/"examples"/PLANS[name][0]/(name+".json")
def digest(data):
    return hashlib.sha256(data).hexdigest()
def cli(exe,code,*args):
    p=subprocess.run([exe,*args],capture_output=True,timeout=480)
    assert CANARY.encode() not in p.stdout+p.stderr
    assert p.returncode==code,(args,code,p.returncode,p.stderr[:300])
    return json.loads(p.stdout) if p.stdout else None

def audit(exe,code,archive,pin,pg,source,docker=False):
    return cli(exe,code,"audit","--bundle",archive,"--sha256",pin,"--plan",source,
               "--pg",pg,*(["--require-docker"] if docker else []))

def verify_record(exe,pg,base,case,pin,docker):
    archive=base/(case+".pcpe")
    expected=PLANS[case][1]
    verdict=VERDICTS[expected]
    assert CANARY.encode() not in archive.read_bytes()
    assert archive.read_bytes().startswith(b"PCPEV01\n")
    for marker in (b'postgres://',b'pg_sleep',b'127.0.0.1',b'UPDATE public',b'SELECT ',b'PASSWORD'):
        assert marker not in archive.read_bytes()
    meta=cli(exe,0,"verify","--bundle",archive,"--sha256",pin)
    assert meta["integrity"]=="valid" and meta["manifest_pinned"] is True and meta["recorded_verdict"]==verdict
    if "signature_verified" in meta:
        assert meta["signature_verified"] is False and meta["signer_key_id"] is None
    decision=audit(exe,expected,archive,pin,pg,plan(case),docker)
    assert decision["recorded_verdict"]==verdict and decision["input_match"] and decision["docker"]==docker
    assert decision["postgres"].split(".")[0]==pg
    with tempfile.TemporaryDirectory() as work:
        work=Path(work)
        folder=work/"case"
        result=cli(exe,0,"unpack","--bundle",archive,"--sha256",pin,"--out",folder)
        assert result["archive_sha256"]==digest(archive.read_bytes())
        manifest=json.loads((folder/"manifest.json").read_bytes())
        assert digest((folder/"manifest.json").read_bytes())==pin
        assert {p.name for p in folder.iterdir()}=={"manifest.json","report.json","observations.json","summary.md"}
        for name,d in manifest["files"].items():
            assert digest((folder/name).read_bytes())==d
        obs=json.loads((folder/"observations.json").read_bytes())
        assert obs["engine"] in ("0.3.0-m3", "0.4.0-m4", "0.5.0-m5", "0.6.0-m6", "1.0.0", "1.0.1", "1.1.0", "1.2.0", "1.3.0", "1.4.0", "1.5.0", "1.6.0", "1.7.0", "1.8.0", "1.9.0", "2.0.0", "2.1.0", "2.2.0", "2.3.0", "2.4.0")
        assert obs["postgres"]==decision["postgres"]
        assert obs["journal"]["steps"]
        if docker:
            assert obs["runtime"]["cleanup_confirmed"]
        for nested in (folder/"out.pcpe",folder/"sub"/"out.pcpe"):
            cli(exe,2,"pack","--bundle",folder,"--out",nested,"--sha256",pin)
            assert not nested.exists()
        replay=work/"repack.pcpe"
        cli(exe,0,"pack","--bundle",folder,"--sha256",pin,"--out",replay)
        assert replay.read_bytes()==archive.read_bytes()
        cli(exe,2,"unpack","--bundle",archive,"--sha256",pin,"--out",folder)
        cli(exe,2,"pack","--bundle",folder,"--sha256",pin,"--out",replay)
        assert replay.read_bytes()==archive.read_bytes()
        assert audit(exe,expected,folder,pin,pg,plan(case),docker)==decision
        policy=work/"policy.json"
        policy.write_text(json.dumps(obs["policy"]))
        rejudge=cli(exe,expected,"judge","--bundle",archive,"--sha256",pin,"--policy",policy)
        assert rejudge==json.loads((folder/"report.json").read_bytes())
        if case=="small":
            low=dict(obs["policy"],min_samples=100)
            policy.write_text(json.dumps(low))
            assert cli(exe,0,"judge","--bundle",archive,"--sha256",pin,"--policy",policy)["verdict"]=="pass"
            assert cli(exe,0,"verify","--bundle",archive,"--sha256",pin)["recorded_verdict"]=="inconclusive"
        if case=="safe":
            negative(exe,pg,docker,archive,pin,work,folder)
    return dict(pg=decision["postgres"],scenario=case,backend="docker" if docker else "native",
                verdict=verdict,verify_exit=0,audit_exit=expected,roundtrip=True,manifest_sha256=pin,
                archive_sha256=digest(archive.read_bytes()),bytes=archive.stat().st_size)

def negative(exe,pg,docker,archive,pin,work,folder):
    assert not audit(exe,3,archive,pin,"17" if pg=="16" else "16",plan("safe"))
    assert not audit(exe,3,archive,pin,pg,plan("partial"))
    if not docker:
        assert not audit(exe,3,archive,pin,pg,plan("safe"),True)
    assert not cli(exe,3,"verify","--bundle",archive,"--sha256","0"*64)
    original=archive.read_bytes()
    bad=work/"bad.pcpe"
    for payload in (b"",original[:-1],original+b"x",b"X"+original[1:],
                    original[:8]+bytes.fromhex("ffffffff")+original[12:],
                    original[:-1]+bytes([original[-1]^1])):
        bad.write_bytes(payload)
        assert not cli(exe,3,"verify","--bundle",bad)
        assert not cli(exe,3,"unpack","--bundle",bad,"--sha256",pin,"--out",work/"rejected")
        assert not (work/"rejected").exists()
    symlink=work/"soft"
    try:
        symlink.symlink_to(archive)
    except OSError as exc:
        if os.name!="nt" or getattr(exc,"winerror",None)!=1314:
            raise
    else:
        assert not cli(exe,3,"verify","--bundle",symlink,"--sha256",pin)
    extra=folder/"unexpected"
    extra.touch()
    assert not cli(exe,3,"verify","--bundle",folder)
    extra.unlink()
    for name in ("summary.md","manifest.json","report.json","observations.json"):
        f=folder/name
        raw=f.read_bytes()
        f.unlink()
        assert not cli(exe,3,"verify","--bundle",folder)
        try:
            f.symlink_to(archive)
        except OSError as exc:
            if os.name!="nt" or getattr(exc,"winerror",None)!=1314:
                raise
        else:
            assert not cli(exe,3,"verify","--bundle",folder)
            f.unlink()
        f.write_bytes(raw+b" ")
        assert not cli(exe,3,"verify","--bundle",folder)
        f.write_bytes(raw)
    report=folder/"report.json"
    original_report=report.read_bytes()
    report.write_bytes(original_report.replace(b'"pass"',b'"fail"',1))
    m=folder/"manifest.json"
    modified=json.loads(m.read_bytes())
    modified["files"]["report.json"]=digest(report.read_bytes())
    m.write_text(json.dumps(modified,indent=2))
    assert not cli(exe,3,"verify","--bundle",folder)
    # An independent source pin must bind the original plan and exact SQL bytes.
    changed=work/"edited"
    shutil.copytree(plan("safe").parent,changed)
    with (changed/"backfill.sql").open("a") as f:
        f.write("\n")
    assert not audit(exe,3,archive,pin,pg,changed/"safe.json")

def live(exe,pg,target,image=None):
    target.mkdir(parents=True)
    doctor=cli(exe,0,"doctor",*(["--docker"] if image else ["--pg",pg]))
    assert doctor["ready"]
    cmd=["docker","--image",image,"--pg",pg] if image else ["run"]
    pins={}
    with tempfile.TemporaryDirectory() as work:
        work=Path(work)
        for case,(_,code) in PLANS.items():
            source=plan(case)
            out=work/case
            assert cli(exe,0,"check","--plan",source)["valid"]
            receipt=cli(exe,code,*cmd,"--plan",source,"--out",out)
            assert receipt["verdict"]==VERDICTS[code]
            pins[case]=receipt["manifest_sha256"]
            arc=target/(case+".pcpe")
            cli(exe,0,"pack","--bundle",out,"--out",arc,"--sha256",pins[case])
            print(verify_record(exe,pg,target,case,pins[case],bool(image)),flush=True)
            restored=work/("restored-"+case)
            cli(exe,0,"unpack","--bundle",arc,"--out",restored,"--sha256",pins[case])
            assert all((restored/f.name).read_bytes()==f.read_bytes() for f in out.iterdir())
    (target/"pins.json").write_text(json.dumps(pins,indent=2)+"\n")
    (target/"doctor.json").write_text(json.dumps(doctor,indent=2)+"\n")

def main():
    if not __debug__:raise RuntimeError("Assertions required")
    ap=argparse.ArgumentParser()
    ap.add_argument("--binary",type=Path,default=ROOT/"bin/pgchangeproof")
    ap.add_argument("--pg",choices=["16","17","18"],required=True)
    ap.add_argument("--record",type=Path)
    ap.add_argument("--image")
    a=ap.parse_args()
    if a.pg=="18" and not a.record: ap.error("Use matrix_110.py for the signed PostgreSQL 18 fixtures")
    if a.image and not a.record:ap.error("Use --record for live Docker tests")
    exe=a.binary.resolve()
    if a.record:
        live(exe,a.pg,a.record,a.image)
        return
    for backend in ("docker","native"):
        base=ROOT/"recordings"/(backend+a.pg)
        pins=json.loads((base/"pins.json").read_bytes())
        assert set(pins)==set(PLANS)
        for case,pin in pins.items():
            print(json.dumps(verify_record(exe,a.pg,base,case,pin,backend=="docker")))
if __name__=="__main__":
    main()
