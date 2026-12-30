"""Local release DAG. Exercise artifact transfer without requesting credentials or provenance."""
from pathlib import Path
import io
import json
import os
import re
import shutil
import tempfile
import zipfile
from test_actions import ROOT, run_local
from promote import q


def replay(reject):
    with tempfile.TemporaryDirectory() as td:
        work = Path(td)
        repo = work/"repo"
        repo.mkdir()
        workflow = (ROOT/".github/workflows/release.yml").read_text().split("  provenance:\n")[0]
        versions = dict(re.findall(r"uses: actions/([\w-]+)@([a-f0-9]{40})",workflow))
        checkout = "      - uses: actions/checkout@"+versions["checkout"]+"\n"
        upload = "      - uses: actions/upload-artifact@"
        # Matrix jobs use three distinct placeholder transports. Package validation
        # and real Linux signing run independently in test_qualification.py.
        workflow = workflow.replace("runs-on: ${{ matrix.os }}","runs-on: ubuntu-24.04")
        build = workflow.index("    steps:")
        workflow = workflow[:build]+"""    steps:
"""+checkout+"""      - name: Supply local transport fixture
        run: |
          mkdir candidate
          cp "transport/$TARGET.zip" "candidate/pgchangeproof-$GITHUB_REF_NAME-$TARGET.zip"
"""+workflow[workflow.index(upload,build):]
        rehearsal = workflow.index("    steps:",workflow.index("  rehearsal:"))
        workflow = workflow[:rehearsal]+"""    steps:
"""+checkout+"""      - name: Use retained Docker outputs
        env:
          PG: ${{ matrix.pg }}
        run: |
          mkdir delivery
          cp "qualification-recordings/docker$PG/accepted/"{manifest.sha256,evidence.pcpe} delivery/
"""+workflow[workflow.index(upload,rehearsal):]
        workflow = workflow.replace("          cargo build --locked --release","          bin/pgchangeproof --version")
        workflow = workflow.replace("target/release/pgchangeproof","bin/pgchangeproof")
        if reject:
            workflow = workflow.replace("          bin/pgchangeproof --version",
                '          cp qualification-recordings/docker18/rejected/{manifest.sha256,evidence.pcpe} received/pg18/')
        for folder in ("ci","qualification-recordings","examples"):
            shutil.copytree(ROOT/folder,repo/folder,ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(ROOT/"examples/qualification/accepted/changes",repo/"changes")
        shutil.copyfile(ROOT/"Cargo.toml",repo/"Cargo.toml")
        (repo/"bin").mkdir()
        shutil.copy2(os.environ.get("PCP_BIN",ROOT/"bin/pgchangeproof"),repo/"bin/pgchangeproof")
        (repo/"transport").mkdir()
        for target in q.TARGETS:
            with zipfile.ZipFile(repo/"transport"/(target+".zip"),"w") as z:
                z.writestr("fixture",target)
        dest=repo/".github/workflows/release.yml"
        dest.parent.mkdir(parents=True)
        dest.write_text(workflow)
        payload = {"ref":"refs/tags/v"+q.VERSION,"after":"1"*40}
        result, files = run_local(repo,work,"push",payload,versions)
        found=[]
        for p in files:
            with zipfile.ZipFile(p) as archive:
                if "qualification.zip" in archive.namelist():
                    with zipfile.ZipFile(io.BytesIO(archive.read("qualification.zip"))) as bundle:
                        found.append(json.loads(bundle.read("qualification.json")))
        if reject:
            if result.returncode==0 or len(files)!=6 or found or "qualification.py" not in result.stdout+result.stderr:
                raise AssertionError("mixed delivery must block qualification")
        elif result.returncode or len(files)!=7 or len(found)!=1 or set(found[0]["targets"])!=set(q.TARGETS):
            print((result.stdout+result.stderr)[-2500:])
            raise AssertionError("release fan-in incomplete")
        print("push", "foreign PG18 plan" if reject else "matching plans",
              "act exit",result.returncode,"archives",len(files),"qualified",len(found),flush=True)


if __name__=="__main__":
    replay(False)
    replay(True)
