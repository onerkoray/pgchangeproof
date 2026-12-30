"""Verify the 1.2.0 signed analysis recordings and derive three-major decisions."""
import argparse
import json
from pathlib import Path
import tempfile
from test_gate import ROOT, PCP, call, prepare

STORE = ROOT / "analysis-recordings"
TRUST = ROOT / "keys/evidence-1.2.0.json"
NATIVE = ("neutral","additive","index_loss","drift","residual","inverse_error","data_loss","untested","rollback","partial")
DOCKER = ("index_loss","additive","staged")
EXPECTED = {
    "neutral": (0,"verified"), "index_loss": (0,"verified"), "additive": (1,"verified"),
    "untested": (0,"not_tested"), "drift": (1,"verified"), "inverse_error": (1,"failed"),
    "residual": (1,"failed"), "data_loss": (1,"failed"), "rollback": (1,"transaction_restored"),
    "partial": (1,"partial_commit"), "staged": (0,"not_tested")
}


def check(value, message):
    if not value:
        raise ValueError(message)


def cli(rc,*args):
    proc=call(PCP,*args)
    check(proc.returncode==rc,f"{args[0]} expected {rc}, got {proc.returncode}")
    return json.loads(proc.stdout)


def plan_path(case,staged):
    if case=="staged":
        return staged
    suite="ledger" if case in ("rollback","partial") else "analysis"
    return ROOT/"examples"/suite/(case+".json")


def arguments(runtime,case,staged):
    plan=plan_path(case,staged)
    args=["gate","--require-pg18","--plan",plan,"--policy",ROOT/"ci/policy.json","--pubkey",TRUST]
    if runtime=="native":
        args.append("--native-lab")
    for pg in ("16","17","18"):
        folder=STORE/(runtime+pg)/case
        args += ["--pg"+pg,folder/"evidence.pcpe","--pin"+pg,(folder/"manifest.sha256").read_text().strip(),
                 "--sig"+pg,folder/"evidence.sig"]
    return args


def replay(runtime,case,staged,private=None):
    plan=plan_path(case,staged)
    rc,state=EXPECTED[case]
    for pg in ("16","17","18"):
        folder=STORE/(runtime+pg)/case
        signed=folder/"evidence.sig"
        data=["--bundle",folder/"evidence.pcpe","--sha256",(folder/"manifest.sha256").read_text().strip()]
        audit=["audit","--pg",pg,"--plan",plan,*data]
        if runtime=="docker":
            audit.append("--require-docker")
        if private:
            check(cli(rc,*audit)["input_match"],"input mismatch")
            if not signed.exists():
                cli(0,"sign","--key",private,*data,"--out",signed)
        auth=["--sig",signed,"--pubkey",TRUST]
        check(cli(0,"verify",*data,*auth)["signature_verified"],"invalid signature")
        check(cli(rc,*audit,*auth)["signature_verified"],"audit signature")
        info=cli(0,"inspect",*data,*auth)
        check(info["engine"]=="1.2.0" and info["signature_verified"],"producer")
        check(info["docker"]==(runtime=="docker"),"runtime")
        a=info["analysis"]
        check(a["rollback"]["state"]==state and a["rollback"]["fresh_restore_schema_match"],case+" recovery")
        check(a["risk"]["score"]==min(100,sum(x["points"] for x in a["risk"]["factors"])),"score")
        if case=="index_loss":
            check(a["plan"]["index_to_seq"] and a["plan"]["shape_changed"] and
                  a["plan"]["cost_ratio_bps"]>=20000 and a["rollback"]["plan_restored"],"index regression")
        if case=="neutral":
            check(a["drift"]["expected_match"] and not a["drift"]["changes"] and a["risk"]["score"]==0,"neutral")
        if case=="drift":
            check(a["drift"]["expected_match"] is False,"drift pin")
        if case=="data_loss":
            check(a["rollback"]["schema_match"] and a["rollback"]["protected_rows"]=="fail","residual rows")
        if case=="inverse_error":
            check(a["rollback"]["sqlstate"]=="42703","inverse error")
        if case=="residual":
            check(a["rollback"]["schema_match"] is False and not a["rollback"]["sqlstate"],"residual schema")
    expected=3 if runtime=="native" and rc==0 else rc
    report=cli(expected,*arguments(runtime,case,staged))
    check(report["signatures_verified"] and len(report["versions"])==3 and report["allow"]==(expected==0),"admission")
    return dict(case=case,runtime=runtime,exit=expected,report=report)


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--sign-key",type=Path)
    ap.add_argument("--native-only",action="store_true")
    args=ap.parse_args()
    if args.sign_key and args.sign_key.resolve().is_relative_to(ROOT):
        ap.error("Keep the lab key outside the checkout")
    with tempfile.TemporaryDirectory() as tmp:
        staged=prepare(Path(tmp))
        for rt,cases in [("native",NATIVE),("docker",DOCKER)]:
            if rt=="docker" and args.native_only:
                continue
            for case in cases:
                print(json.dumps(replay(rt,case,staged,args.sign_key),sort_keys=True),flush=True)
