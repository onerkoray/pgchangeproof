"""Write one row per pinned M2 bundle. Fail before writing on any inconsistency."""
import csv
from pathlib import Path
import subprocess
import sys
from test_migrations import ROOT, CASES, check_evidence, read

exe=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else ROOT/"bin/pgchangeproof"
rows=[]
seen=set()
for pg in ("16","17"):
    for backend in ("docker","native"):
        native=backend=="native"
        base=ROOT/"migrations"/(("native" if native else "pg")+pg)
        pins=read(base/"pins.json")
        assert set(pins)==set(CASES)
        for name in CASES:
            folder=base/name
            result=subprocess.check_output([exe,"verify","--bundle",folder,"--sha256",pins[name]])
            check_evidence(pg,name,folder,native=native)
            obs=read(folder/"observations.json")
            report=read(folder/"report.json")
            rt=obs.get("runtime",{})
            j=obs["journal"]
            f=j["failure"] or {}
            status=[step["state"] for step in j["steps"]]
            diff=j["recheck"]["protected_rows"] if f else obs["delta"]
            if not native:
                assert rt["run_id"] not in seen
                seen.add(rt["run_id"])
            rows.append(dict(backend=backend,postgres=obs["postgres"],scenario=name,
                expected="fail" if CASES[name][1] else "pass",actual=report["verdict"],
                failure_phase=f.get("phase"),ordinal=f.get("at"),sqlstate=f.get("sqlstate"),
                sequence=" / ".join(status),changed_accounts=diff["changed"],total_us=obs["migration_us"],
                fixture_restored=next(c["status"] for c in report["checks"] if c["rule"]=="fresh_restore"),
                cleanup_confirmed=rt.get("cleanup_confirmed"),run_id=rt.get("run_id"),
                manifest_sha256=pins[name]))
assert len(rows)==36 and len(seen)==18
with (ROOT/"docs/results.csv").open("w",newline="") as out:
    writer=csv.DictWriter(out,fieldnames=rows[0].keys())
    writer.writeheader()
    writer.writerows(rows)
