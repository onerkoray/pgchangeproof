"""Validate a portable build without a browser. Optionally write a reproducible static site ZIP."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import re
import struct
import tomllib
import zipfile

from privacy import audit
from site_docs import guides

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "dist/site"
FILES = {"index.html", "site-manifest.json", "kit.json", "favicon.svg", "favicon.ico",
         "favicon-96.png", "apple-touch-icon.png", "og.png"}


def require(value, message):
    if not value:
        raise ValueError(message)


def validate(preview=False):
    version = tomllib.loads((ROOT/"Cargo.toml").read_text())["workspace"]["package"]["version"]
    require(set(f.name for f in SITE.iterdir()) == FILES, "Unexpected site inventory")
    require(audit(SITE) == len(FILES), "Incomplete privacy check")
    for name in FILES - {"index.html"}:
        require((SITE/name).read_bytes() == (ROOT/"web"/name).read_bytes(), name)
    for name, size in [("og.png", (1200, 630)), ("apple-touch-icon.png", (180, 180)), ("favicon-96.png", (96, 96))]:
        require(struct.unpack(">II", (SITE/name).read_bytes()[16:24]) == size, "Image dimensions")
    page = (SITE/"index.html").read_bytes()
    require(page == (ROOT/f"PgChangeProof-{version}.html").read_bytes(), "Offline app differs")
    html = page.decode("utf-8")
    meta = json.loads((SITE/"kit.json").read_bytes())
    manifest = json.loads((SITE/"site-manifest.json").read_bytes())
    require(manifest["version"] == version and meta["id"] == manifest["slug"], "Identity mismatch")
    for region in ["head", "brand", "foot"]:
        require(html.count(f"<!-- kd:{region} -->") == html.count(f"<!-- /kd:{region} -->") == 1, region)
    require(html.count("<script>") == html.count("</script>") == 1, "Unexpected scripts")
    script = html.split("<script>")[1].split("</script>")[0]
    digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    require("script-src 'sha256-" + digest + "';" in html and "default-src 'none'" in html, "Script policy")
    require(not re.search(r'(?:href|src)="(?:https?:)?//', html), "Remote reference")
    body = html.split("<script>")[0]
    ids = re.findall(r'\bid="([^"]+)"', body)
    require(len(set(ids)) == len(ids), "Duplicate IDs")
    data, _ = json.JSONDecoder().raw_decode(script.split("const DATA = ", 1)[1])
    require(data["guides"] == guides(ROOT), "Stale documentation")
    require(data["preflight"] == json.loads((ROOT/"docs/v1-preflight.json").read_bytes()), "Gate data")
    blocked={item["name"] for item in data["preflight"]["steps"] if not item["ok"]}
    if preview:
        require('class="preview-banner"' in html and not data["preflight"]["passed"],"Preview marker")
        require(blocked=={"recovery_replay","recovery_controls","daily_assessment"}, "Unexpected blocked checks")
    else:
        require(data["preflight"]["passed"] and not blocked,"Incomplete checks")
    expected = [json.loads(line) for line in (ROOT/"docs/matrix-240.jsonl").read_bytes().splitlines()]
    require(data["qualification"] == expected, "Different qualification results")
    receipts = {r["archive_sha256"] for r in data["catalogue"] if r["milestone"] == version}
    require(len(receipts) == 6, "Expected six distinct receipts")
    for case in expected:
        for row in case["versions"]:
            require(row["digest"] in receipts and row["signature_verified"], "Unsigned or missing receipt")
    require(data["stress"] == json.loads((ROOT/"docs/stress-170.json").read_bytes()),"Stale stress review")
    require(data["stress"]["admission"] is False and len(data["stress"]["results"])==3,"Scope")
    require(data["contention"] == json.loads((ROOT/"docs/contention-180.json").read_bytes()), "Stale mixed workload")
    require(data["contention"]["admission"] is False and len(data["contention"]["results"]) == 3, "Scope")
    require(data["endurance"] == json.loads((ROOT/"docs/endurance-190.json").read_bytes()), "Stale endurance run")
    require(data["endurance"]["admission"] is False and len(data["endurance"]["results"]) == 3, "Scope")
    name="canary-240.json" if preview else "recovery-240.json"
    require(data["recovery"] == json.loads((ROOT/"docs"/name).read_bytes()), "Stale recovery review")
    for key,file in (("failover","failover-240.json"),("quorum","quorum-230.json"),("partition","partition-230.json"),("ha","ha-210.json"),("incident","incident-200.json"),("promotions","promotion-200.json")):
        require(data[key] == json.loads((ROOT/"docs"/file).read_bytes()), "Stale investigation")
        require(data[key]["admission"] is False,"Diagnostic use only")
    require(preview or data["assessment"] == json.loads((ROOT/"docs/daily-240.json").read_bytes()), "Stale daily assessment")
    require(data["failover"]["accepted"] is True and data["failover"]["independent_hosts"] is False, "Failover scope")
    require(data["recovery"]["daily_profile"] is (not preview) and data["recovery"]["admission"] is False, "Profile")
    projects = data["history"]
    require(len(projects) == 24 and {r["project"] for r in projects} == {"catalog","orders"}, "Lab history")
    signed = {r["archive_sha256"] for r in data["catalogue"] if r["signed"]}
    for row in projects:
        require(len(row["archives"]) == 3 and set(row["archives"]) <= signed, "Unverified project history")
    for route in manifest["routes"]:
        require("page-" + route[1:] in ids and f'href="{route}"' in body, "Missing route")
    print(f"Site {version} passed with {len(data['guides'])} guides and {len(receipts)} current receipts")


def archive(path):
    with zipfile.ZipFile(path, "x", compression=zipfile.ZIP_DEFLATED) as out:
        for name in sorted(FILES):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            out.writestr(info, (SITE/name).read_bytes(), compress_type=zipfile.ZIP_DEFLATED)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--zip", type=Path)
    parser.add_argument("--preview",action="store_true")
    args = parser.parse_args()
    validate(args.preview)
    if args.zip:
        archive(args.zip)
