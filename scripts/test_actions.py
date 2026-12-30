"""Offline act integration. Real artifact actions, local checkout and previously recorded Docker runs."""
from pathlib import Path
import json
import hashlib
import os
import shutil
import subprocess
import tempfile
import zipfile
import socket
import sys
import re

ROOT = Path(__file__).resolve().parents[1]


def run_local(repo, work, event, payload, versions):
    env = dict(PATH=os.environ["PATH"], HOME=str(work), NO_PROXY="127.0.0.1,localhost", LANG="C.UTF-8")
    def git(*args):
        subprocess.run(["git", *args], cwd=repo, env=env, check=True, stdout=subprocess.DEVNULL)
    git("init", "-b", "main")
    git("remote", "add", "origin", "https://github.com/example/pcp-fixture.git")
    git("add", ".")
    git("-c", "user.email=ci", "-c", "user.name=Lab", "commit", "-m", "offline fixture")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = str(s.getsockname()[1])
    if event in ("merge_group","pull_request","workflow_dispatch"):
        payload["repository"] = {"full_name": "example/pcp-fixture"}
    if event == "merge_group" and not payload.pop("mismatch", False):
        payload["merge_group"]["head_sha"] = subprocess.check_output(
            ["git","rev-parse","HEAD"],cwd=repo,env=env,text=True).strip()
    (work/"event.json").write_text(json.dumps(payload))
    cmd = [os.environ.get("ACT_BIN", "act"), event, "-e", str(work/"event.json"), "-P", "ubuntu-24.04=-self-hosted",
           "--no-cache-server", "--action-offline-mode", "--artifact-server-path", str(work/"store"),
           "--artifact-server-addr", "127.0.0.1", "--artifact-server-port", port,
           "--action-cache-path", str(work/"cache"), "--concurrent-jobs", "1"]
    for action in ("upload-artifact", "download-artifact"):
        src = (Path(os.environ["ACTION_SOURCES"])/action).resolve()
        entry, digest = {
            "upload-artifact": ("dist/upload/index.js","168c44946cba03564808c19b83a72601e6d1d6f57081dbd2d6e2ea1cedc522f5"),
            "download-artifact": ("dist/index.js","7834b909df0fd656f5ac1c4c4ab4ee3b5e2673e4f4f763549d8abbca16bc5bbe")
        }[action]
        assert (src/"action.yml").exists() and hashlib.sha256((src/entry).read_bytes()).hexdigest() == digest
        cmd.extend(["--local-repository", f"actions/{action}@{versions[action]}={src}"])
    run = subprocess.run(cmd, env=env, cwd=repo, capture_output=True, timeout=120, text=True)
    files = [p for p in (work/"store").rglob("*") if p.is_file() and zipfile.is_zipfile(p)]
    return run, files


def replay(case):
    with tempfile.TemporaryDirectory() as td:
        work = Path(td)
        repo = work / "repo"
        repo.mkdir()
        workflow = (ROOT / ".github/workflows/migration.yml").read_text()
        versions = dict(re.findall(r"uses: actions/([\w-]+)@([a-f0-9]{40})", workflow))
        # Retain the DAG, envelope, pin channel, admission and pinned artifact steps.
        checkout = """      - uses: actions/checkout@%s
      - run: |
          mkdir -p trusted/target/debug
          cp bin/pgchangeproof trusted/target/debug/
          cp -r ci examples trusted/
          mkdir candidate
          cp -r examples/qualification/accepted/changes candidate/
""" % versions["checkout"]
        workflow, count = re.subn(r"      - name: Load reviewed engine.*?(?=      - name: Stage the ordered)", checkout, workflow, flags=re.S)
        assert count == 4
        workflow = workflow.replace("run: cargo build --locked", "run: target/debug/pgchangeproof --version")
        for pg in ["16", "17", "18"]:
            cmd = f"mkdir ../delivery && cp ../qualification-recordings/docker{pg}/accepted/{{evidence.pcpe,manifest.sha256}} ../delivery/"
            if case == "missing" and pg == "18":
                cmd = "exit 4"
            workflow = workflow.replace(f"bash ci/live.sh {pg}", cmd)
        if case in ("sql","pr_fail"):
            workflow=workflow.replace("/accepted/","/rejected/")
        if case == "attempt":
            workflow=workflow.replace("run: python3 -I trusted/ci/exchange.py admit",
                                       "run: GITHUB_RUN_ATTEMPT=99 python3 -I trusted/ci/exchange.py admit")
        if case == "risk":
            workflow=workflow.replace('PCP_MAX_RISK: "49"','PCP_MAX_RISK: "0"')
        if case == "corrupt":
            workflow = workflow.replace("run: python3 -I trusted/ci/exchange.py admit",
                                        "run: |\n          echo bad >> received/pg16/evidence.pcpe\n          python3 -I trusted/ci/exchange.py admit")
        for folder in ["changes", "ci", "qualification-recordings", "examples"]:
            shutil.copytree(ROOT / folder, repo / folder, ignore=shutil.ignore_patterns("__pycache__"))
        if case in ("sql","pr_fail"):
            (repo/"examples/qualification/accepted/changes/001_backfill.sql").unlink()
            (repo/"examples/qualification/accepted/changes/002_require.sql").rename(repo/"examples/qualification/accepted/changes/001_require.sql")
        (repo/"bin").mkdir()
        shutil.copy2(os.environ.get("PCP_BIN",ROOT/"bin/pgchangeproof"),repo/"bin/pgchangeproof")
        if case in ("policy", "deny"):
            p = repo / "ci/policy.json"
            p.write_text(json.dumps(dict(json.loads(p.read_text()), **({"min_samples":500} if case == "policy" else {"max_post_p95_us":1}))))
        dest = repo / ".github/workflows/migration.yml"
        dest.parent.mkdir(parents=True)
        dest.write_text(workflow)
        event = {"pass":"pull_request", "deny":"merge_group","queue":"merge_group","pr_fail":"pull_request"}.get(case, "workflow_dispatch")
        payload = {"pull_request":{"action":"synchronize","pull_request":{"number":12,"base":{"sha":"a"*40,"ref":"main"},"head":{"sha":"c"*40,"ref":"change"}}},
                   "merge_group":{"action":"checks_requested","merge_group":{"base_sha":"b"*40,"head_sha":"c"*40}}}.get(event, {})
        run, files = run_local(repo,work,event,payload,versions)
        decision = None
        archives = set()
        for p in files:
            with zipfile.ZipFile(p) as z:
                if "decision.json" in z.namelist():
                    decision = json.loads(z.read("decision.json"))
                    assert "summary.md" in z.namelist()
                elif "evidence.pcpe" in z.namelist():
                    assert set(z.namelist()) == {"evidence.pcpe", "manifest.sha256", "receipt.json"}
                    pg = json.loads(z.read("receipt.json"))["pg"]
                    trial = "rejected" if case in ("sql","pr_fail") else "accepted"
                    assert z.read("evidence.pcpe") == (ROOT/f"qualification-recordings/docker{pg}/{trial}/evidence.pcpe").read_bytes()
                    archives.add(pg)
        try:
            assert (run.returncode == 0) == (case in ("pass","queue"))
            if case == "missing":
                assert archives == {"16","17"} and decision is None and "Block incomplete rehearsals" in run.stderr+run.stdout
            else:
                assert archives == {"16","17","18"} and len(files) == 4
                assert decision["allow"] is (case in ("pass","queue"))
                assert decision["verdict"] == {"pass":"pass","queue":"pass","pr_fail":"fail", "policy":"inconclusive", "corrupt":"invalid", "deny":"fail","risk":"fail","attempt":"invalid","sql":"fail"}[case]
                if case in ("sql","deny"):
                    assert [row["effective"] for row in decision["versions"]] == ["fail"] * 3
                if case == "risk":
                    assert all("max_risk" in r["analysis_findings"] for r in decision["versions"])
                if decision["verdict"] != "invalid":
                    assert decision["trigger"]["event"] == event
                    assert all(x["trigger"] == decision["trigger"] for x in decision["receipts"])
                    if event == "merge_group":
                        assert decision["trigger"]["head"] == decision["commit"]
                    elif event == "pull_request":
                        assert decision["trigger"]["change"] == 12 and decision["trigger"]["head"] == "c"*40
                if case in ("pass","deny"):
                    assert decision["base"] == ("a" if case=="pass" else "b")*40
                if case == "pass" and "PCP_SAMPLE" in os.environ:
                    export = Path(os.environ["PCP_SAMPLE"])
                    export.mkdir()
                    for archive in files:
                        with zipfile.ZipFile(archive) as item:
                            name = "decision" if "decision.json" in item.namelist() else "pg"+json.loads(item.read("receipt.json"))["pg"]
                        shutil.copyfile(archive, export/(name+".zip"))
        except (AssertionError, TypeError):
            print((run.stdout+run.stderr)[-4800:], file=sys.stderr)
            print("ZIPs", len(files), "verdict", decision and decision.get("verdict"), file=sys.stderr)
            raise
        print(event, case, "act exit", run.returncode, "archives", len(files), "decision", decision["verdict"] if decision else "blocked upstream", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Enable assertions")
    for scenario in sys.argv[1:] or ["pass", "queue", "deny", "pr_fail", "policy", "risk", "corrupt", "missing", "attempt", "sql"]:
        replay(scenario)
