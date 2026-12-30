"""Build the unified flagship offline app for the current version
from CLI-verified `inspect`, `lint`, `demo-keyring.json`, `v1-preflight.json`,
`release-manifest.json`, and CycloneDX 1.5 SBOM.
"""
import base64
import advice
import daily_assess
import stress_review
import contention_review
import endurance_review
import recovery_review
import ha_review
import partition_review
import quorum_review
import failover_review
import incident_review
import promotion_review
import hashlib
from html import escape
import json
import os
from pathlib import Path
import subprocess
import tomllib
from release_info import VERSION

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BIN = ROOT / ("target/release/pgchangeproof.exe" if os.name == "nt" else "target/release/pgchangeproof")
if not DEFAULT_BIN.is_file():
    DEFAULT_BIN = ROOT / ("bin/pgchangeproof.exe" if os.name == "nt" else "bin/pgchangeproof")
PCP = Path(os.environ.get("PCP_BIN", DEFAULT_BIN)).resolve()
DEMO_KEYRING = ROOT / "keys/demo-keyring.json"
LIVE_KEYS = ROOT / f"keys/evidence-{VERSION}.json"
# Earlier releases keep their receipts in versioned directories.
QUALIFIED = ("1.4.0","1.5.0","1.6.0","1.7.0","1.8.0","1.9.0","2.0.0","2.1.0","2.2.0","2.3.0")
SIG_STORE = ROOT / "ci-recordings/signatures"


def run_json(*args, allow_rc=(0,)):
    res = subprocess.run([str(a) for a in args], capture_output=True, text=True, timeout=40)
    if res.returncode not in allow_rc:
        raise RuntimeError(f"CLI failed ({res.returncode}): {args}\n{res.stderr}")
    return json.loads(res.stdout)


def read_observations_from_source(source: Path):
    if source.is_dir():
        return json.loads((source / "observations.json").read_text(encoding="utf-8"))
    raw = source.read_bytes()
    assert raw.startswith(b"PCPEV01\n"), f"bad magic in {source}"
    pos = 8
    parts = []
    for _ in range(4):
        n = int.from_bytes(raw[pos:pos + 4], "big")
        pos += 4
        parts.append(raw[pos:pos + n])
        pos += n
    return json.loads(parts[1].decode("utf-8"))


def collect_catalogue():
    entries = []

    def add_entry(milestone, source: Path, pin: str, scenario: str, runtime: str, sig: Path = None):
        args = [PCP, "inspect", "--bundle", source, "--sha256", pin]
        if sig:
            args += ["--sig", sig, "--pubkey", ROOT/f"keys/evidence-{milestone}.json" if milestone.startswith(("1.","2.")) else DEMO_KEYRING]
        doc = run_json(*args)
        rel = str(source.relative_to(ROOT)).replace("\\", "/")
        entries.append({
            "milestone": milestone,
            "advice": advice.recommendations(doc) if milestone==VERSION else [],
            "analysis": doc.get("analysis"),
            "file": rel,
            "scenario": scenario,
            "runtime": runtime,
            "postgres": doc["postgres"],
            "engine": doc["engine"],
            "verdict": doc["recorded_verdict"],
            "manifest_sha256": doc["manifest_sha256"],
            "archive_sha256": doc["archive_sha256"],
            "signed": doc["signature_verified"],
            "signer_key_id": doc["signer_key_id"],
            "baseline_p95_us": doc["metrics"]["baseline_p95_us"],
            "during_p95_us": doc["metrics"]["during_p95_us"],
            "post_p95_us": doc["metrics"]["post_p95_us"],
            "post_samples": doc["metrics"]["window_counts"]["post"],
            "max_wait_us": doc["metrics"]["locks"]["max_wait_us"],
            "migration_us": doc["migration_us"],
            "sqlstate": doc["migration_sqlstate"],
        })

    for folder in ("evidence16", "evidence"):
        base = ROOT / folder
        pins = json.loads((base / "pins.json").read_text(encoding="utf-8"))
        for case in sorted(pins):
            add_entry("M1", base / case, pins[case], case, "docker")

    for folder, rt in [("pg16", "docker"), ("native16", "native"), ("pg17", "docker"), ("native17", "native")]:
        base = ROOT / "migrations" / folder
        pins = json.loads((base / "pins.json").read_text(encoding="utf-8"))
        for case in sorted(pins):
            add_entry("M2-Mig", base / case, pins[case], case, rt)

    for folder, rt in [("docker16", "docker"), ("native16", "native"), ("docker17", "docker"), ("native17", "native")]:
        base = ROOT / "workloads" / folder
        pins = json.loads((base / "pins.json").read_text(encoding="utf-8"))
        for case in sorted(pins):
            add_entry("M2-Load", base / case, pins[case], case, rt)

    for folder, rt in [("docker16", "docker"), ("native16", "native"), ("docker17", "docker"), ("native17", "native")]:
        base = ROOT / "recordings" / folder
        pins = json.loads((base / "pins.json").read_text(encoding="utf-8"))
        for case in sorted(pins):
            add_entry("M3", base / f"{case}.pcpe", pins[case], case, rt)

    for rt in ("docker", "native"):
        for pg in ("16", "17"):
            for case in ("safe", "partial", "small"):
                rec = ROOT / "ci-recordings" / f"{rt}{pg}" / case
                pin = (rec / "manifest.sha256").read_text(encoding="utf-8").strip()
                sig = SIG_STORE / f"{rt}{pg}" / case / "evidence.sig"
                add_entry("M4/M5", rec / "evidence.pcpe", pin, case, rt, sig=sig)

                live = ROOT / "live-recordings" / f"{rt}{pg}" / case
                add_entry("1.0.1", live/"evidence.pcpe", (live/"manifest.sha256").read_text().strip(), case, rt, sig=live/"evidence.sig")
    for runtime in ("docker", "native"):
        for pg in ("16", "17", "18"):
            for case in ("safe", "partial", "small"):
                live = ROOT/"validation"/(runtime+pg)/case
                add_entry("1.1.0", live/"evidence.pcpe", (live/"manifest.sha256").read_text().strip(),
                          case, runtime, sig=live/"evidence.sig")
    base = ROOT/"migrations/native18"
    for case, pin in sorted(json.loads((base/"pins.json").read_bytes()).items()):
        add_entry("M2-Mig",base/case,pin,case,"native")
    for item in sorted((ROOT/"analysis-recordings").glob("*/*/evidence.pcpe")):
        folder=item.parent
        runtime="docker" if folder.parent.name.startswith("docker") else "native"
        add_entry("1.2.0",item,(folder/"manifest.sha256").read_text().strip(),folder.name,runtime,sig=folder/"evidence.sig")
    for item in sorted((ROOT/"calibration-recordings").glob("*/*/evidence.pcpe")):
        folder = item.parent
        runtime = "docker" if folder.parent.name.startswith("docker") else "native"
        scenario = ("isolated-" if folder.parent.name.startswith("isolated") else "") + folder.name
        add_entry("1.3.0", item, (folder/"manifest.sha256").read_text().strip(), scenario, runtime, sig=folder/"evidence.sig")
        profiles = entries[-1]["analysis"]["profiles"]
        for row in profiles:
            for side in ("before", "after"):
                m = row[side]
                row[side] = dict(tree=[n["kind"] for n in m["shape"]["nodes"]],
                                 q=m["max_qerror_bps"], blocks=m["shared_blocks"])
        entries[-1]["analysis"] = {"profiles": profiles}
    releases = [(v, "qualification-"+v.replace(".","")) for v in QUALIFIED] + [(VERSION, "qualification-recordings")]
    for milestone, name in releases:
        for item in sorted((ROOT/name).glob("*/*/evidence.pcpe")):
            folder = item.parent
            add_entry(milestone, item, (folder/"manifest.sha256").read_text().strip(), folder.name, "docker",
                      sig=folder/"evidence.sig")
    return sorted(entries, key=lambda row: row["milestone"] != VERSION)


def collect_simulator():
    records = []
    for rt in ("docker", "native"):
        for pg in ("16", "17", "18"):
            for case in ("safe", "partial", "small"):
                rec = ROOT / "validation" / f"{rt}{pg}" / case
                arc = rec / "evidence.pcpe"
                pin = (rec / "manifest.sha256").read_text(encoding="utf-8").strip()
                sig = rec / "evidence.sig"
                doc = run_json(PCP, "inspect", "--bundle", arc, "--sha256", pin, "--sig", sig, "--pubkey", ROOT/"keys/evidence-1.1.0.json")
                obs = read_observations_from_source(arc)
                records.append({
                    "runtime": rt,
                    "pg_major": pg,
                    "postgres": doc["postgres"],
                    "scenario": case,
                    "original_verdict": doc["recorded_verdict"],
                    "manifest_sha256": doc["manifest_sha256"],
                    "archive_sha256": doc["archive_sha256"],
                    "signature_verified": doc["signature_verified"],
                    "signer_key_id": doc["signer_key_id"],
                    "migration_us": doc["migration_us"],
                    "migration_sqlstate": doc["migration_sqlstate"],
                    "journal": doc["metrics"]["journal_summary"],
                    "locks": doc["metrics"]["locks"],
                    "baseline_us": sorted(obs["baseline"]["us"]),
                    "during_us": sorted(obs["during"]["us"]),
                    "post_us": sorted(obs["post"]["us"]),
                    "file": f"validation/{rt}{pg}/{case}/evidence.pcpe",
                })
    return records


def collect_lint_samples():
    out = []
    for label, rel in [
        ("safe.json", "examples/ledger/safe.json"),
        ("partial.json", "examples/ledger/partial.json"),
        ("concurrent.json", "examples/ledger/concurrent.json"),
        ("small.json", "examples/load/small.json"),
    ]:
        p = ROOT / rel
        if not p.is_file():
            continue
        doc = run_json(PCP, "lint", "--plan", p, allow_rc=(0, 1))
        out.append({
            "label": label,
            "plan": rel,
            "steps": doc["steps"],
            "errors": doc["errors"],
            "warnings": doc["warnings"],
            "findings": doc["findings"],
        })
    return out


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--preview", action="store_true",help="Build the labeled 10-minute development preview")
    preview = parser.parse_args().preview
    cargo = tomllib.loads((ROOT / "Cargo.toml").read_text(encoding="utf-8"))
    version = cargo["workspace"]["package"]["version"]
    preflight = json.loads((ROOT / "docs/v1-preflight.json").read_text(encoding="utf-8"))
    blocked={item["name"] for item in preflight["steps"] if not item["ok"]}
    pending = {"recovery_controls", "recovery_replay", "daily_assessment"}
    if preflight["version"] != version or preflight["passed"] is not (not blocked):
        parser.exit(3, "Preflight metadata is inconsistent. Run preflight again.\n")
    if blocked == pending and not preview:
        parser.exit(3, "Release blocked. The signed 24-hour recovery campaign is pending.\n")
    if blocked != (pending if preview else set()):
        parser.exit(3, "Preflight results do not match the requested build profile.\n")
    canary = ROOT/f"canary-{VERSION.replace('.','')}"
    recovery = (recovery_review.review(store=canary/"soak",drills=canary/"drills",
                trust=canary/"lab.pub",cli=PCP,minutes=10,rounds=3) if preview else
                recovery_review.review(cli=PCP))
    assessment = None if preview else daily_assess.assess(recovery_review.DAILY,
                 hashlib.sha256(recovery_review.DAILY_TRUST.read_bytes()).hexdigest(),cli=PCP)
    cdx = json.loads((ROOT / f"sbom/pgchangeproof-{version}.cdx.json").read_text(encoding="utf-8"))
    release = json.loads((ROOT / "dist/release/release-manifest.json").read_text(encoding="utf-8"))
    keyring = json.loads(LIVE_KEYS.read_text(encoding="utf-8"))

    catalogue = collect_catalogue()
    assert len(catalogue) == 323
    simulator = collect_simulator()
    assert len(simulator) == 18
    lint_samples = collect_lint_samples()

    lock_sha = next(
        p["value"] for p in cdx["metadata"]["component"]["properties"]
        if p["name"] == "pgchangeproof:cargo-lock-sha256"
    )
    sbom_rows = []
    for c in cdx["components"]:
        lic = c["licenses"][0]["expression"] if c.get("licenses") else "NOASSERTION"
        chk = c["hashes"][0]["content"] if c.get("hashes") else ""
        is_local = any(p["name"] == "pgchangeproof:workspace-member" for p in c.get("properties", []))
        sbom_rows.append({"name": c["name"], "version": c["version"], "license": lic, "checksum": chk, "local": is_local})

    from matrix_130 import CASES, VERSIONS, run_group
    from matrix_240 import replay
    from site_docs import guides
    from site_history import samples
    data = {
        "guides": guides(ROOT),
        "history": samples(),
        "stress": stress_review.review(cli=PCP),
        "contention": contention_review.review(cli=PCP),
        "endurance": endurance_review.review(cli=PCP),
        "failover": failover_review.review(cli=PCP),
        "assessment": assessment,
        "quorum": quorum_review.review(cli=PCP),
        "partition": partition_review.review(cli=PCP),
        "ha": ha_review.review(cli=PCP),
        "recovery": recovery,
        "incident": incident_review.review(cli=PCP),
        "promotions": promotion_review.review(),
        "sql": {case: [p.read_text(encoding="utf-8").strip() for p in sorted(
            (ROOT/"examples/qualification"/case/"changes").glob("*.sql"))] for case in ("accepted", "rejected")},
        "qualification": [replay(case) for case in ("accepted","rejected")],
        "calibration": [run_group(pg, case) for case in CASES for pg in VERSIONS],
        "version": version,
        "keyring": keyring,
        "lint_samples": lint_samples,
        "simulator": simulator,
        "catalogue": catalogue,
        "preflight": preflight,
        "release": release,
        "sbom": {"total": len(sbom_rows), "lock_sha256": lock_sha, "components": sbom_rows},
    }

    web = ROOT / "web"
    kit = (web / "kit.css").read_text(encoding="utf-8")
    for font in sorted((web / "fonts").glob("*.woff2")):
        kit = kit.replace(
            f"url(fonts/{font.name})",
            "url(data:font/woff2;base64," + base64.b64encode(font.read_bytes()).decode("ascii") + ")",
        )
    licenses = "\n".join(f.read_text(encoding="utf-8") for f in sorted((web / "fonts").glob("*.txt")))
    html = (web / "app_v1.template").read_text(encoding="utf-8")
    for key, name in (("SITE", "site.template"), ("ART", "architecture.svg"),
                      ("SITE_CSS", "site.css"), ("SITE_JS", "site.js"),
                      ("HISTORY", "history.template"), ("HISTORY_JS", "history.js"),
                      ("HISTORY_CSS", "history.css"), ("STRESS","stress.template"),
                      ("STRESS_JS","stress.js"),("STRESS_CSS","stress.css"),
                      ("CONTENTION","contention.template"),("CONTENTION_JS","contention.js"),
                      ("CONTENTION_CSS","contention.css"),
                      ("ENDURANCE","endurance.template"),("ENDURANCE_JS","endurance.js"),
                      ("ENDURANCE_CSS","endurance.css"),("RECOVERY","recovery.template"),
                      ("RECOVERY_JS","recovery.js"),("RECOVERY_CSS","recovery.css")):
        html = html.replace("__" + key + "__", (web/name).read_text(encoding="utf-8"))
    brand = json.loads((web/"site-manifest.json").read_bytes())["brand_svg"]
    icon = base64.b64encode((web/"favicon.svg").read_bytes()).decode("ascii")
    html = html.replace("__BRAND__", brand).replace("__ICON__", icon)
    html = html.replace("__KIT__", kit).replace("__OFL__", licenses)
    if preview:
        html = html.replace('<main id="main" tabindex="-1">','<main id="main" tabindex="-1"><p class="preview-banner">Development preview · 10-minute canary · 24-hour qualification pending</p>')
    html = html.replace("__VERSION__", version)
    html = html.replace("__GATES__", f"{preflight['steps_passed']}/{preflight['steps_total']}")
    html = html.replace("__DATA__", json.dumps(data, separators=(",", ":")).replace("<", "\\u003c"))

    metadata = json.loads((web/"kit.json").read_bytes())
    html = html.replace("__DESCRIPTION__", escape(metadata["description"]))
    html = html.replace("__TITLE__", escape(metadata["title"]))
    script = html.split("<script>", 1)[1].split("</script>", 1)[0]
    digest = base64.b64encode(hashlib.sha256(script.encode("utf-8")).digest()).decode("ascii")
    html = html.replace("__SCRIPT_HASH__", digest)
    out = ROOT / f"PgChangeProof-{version}.html"
    out.write_bytes(html.encode("utf-8"))
    site = ROOT/"dist/site"
    site.mkdir(parents=True,exist_ok=True)
    (site/"index.html").write_bytes(out.read_bytes())
    for name in ("site-manifest.json", "favicon.svg", "kit.json", "favicon.ico", "favicon-96.png", "apple-touch-icon.png", "og.png"):
        (site/name).write_bytes((web/name).read_bytes())
    print(f"Built {out.name} ({out.stat().st_size} bytes, {len(catalogue)} catalogue, {len(simulator)} sim, {len(lint_samples)} lint samples)")


if __name__ == "__main__":
    main()
