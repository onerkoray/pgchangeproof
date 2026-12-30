"""Local smoke tests for synthetic SQL canaries, cancellation and CLI contracts."""
import argparse
import json
import signal
import subprocess
import tempfile
import time
import shutil
from pathlib import Path
from test_evidence import ROOT, CANARY, cli, plan

def main():
    if not __debug__:raise RuntimeError("Assertions required")
    p=argparse.ArgumentParser()
    p.add_argument("--binary",type=Path,default=ROOT/"bin/pgchangeproof")
    p.add_argument("--pg",choices=["16","17"],required=True)
    args=p.parse_args()
    exe=args.binary.resolve()
    pg=args.pg
    print("PostgreSQL",pg,cli(exe,0,"doctor","--pg",pg)["tools"]["postgres"])
    for cmd in ["check","doctor","run","docker","cleanup","pack","unpack","verify","audit","judge"]:
        text=subprocess.check_output([exe,cmd,"--help"],text=True)
        assert "Usage:" in text
    assert not cli(exe,4,"doctor","--pg","16" if pg=="17" else "17")
    assert not cli(exe,2,"doctor","--pg","15")
    with tempfile.TemporaryDirectory() as tmp:
        base=Path(tmp)
        src=base/"ledger"
        shutil.copytree(plan("safe").parent,src)
        pin_dir=base/"canary"
        sql=src/"backfill.sql"
        sql.write_text(sql.read_text().rstrip()+" /* "+CANARY+" */\n")
        receipt=cli(exe,0,"run","--plan",src/"safe.json","--out",pin_dir)
        arc=base/"canary.pcpe"
        cli(exe,0,"pack","--bundle",pin_dir,"--out",arc,"--sha256",receipt["manifest_sha256"])
        assert CANARY.encode() not in arc.read_bytes()
        assert not cli(exe,2,"run","--plan",src/"safe.json","--out",pin_dir)
        # Prove that SQL text present in a database conversion error stays out of the record.
        sql.write_text("SELECT '"+CANARY+"'::bigint")
        failure=base/"failure"
        receipt=cli(exe,1,"run","--plan",src/"safe.json","--out",failure)
        assert json.loads((failure/"observations.json").read_bytes())["migration_sqlstate"]=="22P02"
        assert all(CANARY.encode() not in f.read_bytes() for f in failure.iterdir())
        print("Successful SQL and error canaries absent from receipts, logs and evidence")
        sql.write_text("SELECT pg_sleep(5)")
        out=base/"stopped"
        child=subprocess.Popen([exe,"run","--plan",src/"safe.json","--out",out],
                               stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        time.sleep(0.4)
        child.send_signal(signal.SIGTERM)
        stdout,stderr=child.communicate(timeout=45)
        assert child.returncode==130 and not out.exists() and not stdout,(child.returncode,stderr)
        print("SIGTERM returned 130 and no bundle was published")
if __name__=="__main__":
    main()
