"""Deterministic offline SBOM generator (CycloneDX 1.5 + SPDX 2.3) from Cargo.lock and Cargo.toml."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tomllib

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TIMESTAMP = "2026-12-24T00:00:00Z"


def load_license_map():
    """Parse docs/DEPENDENCIES.md as baseline and augment with Cargo registry Cargo.toml files."""
    licenses = {}
    dep_doc = ROOT / "docs/DEPENDENCIES.md"
    if dep_doc.is_file():
        for line in dep_doc.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^\|\s*\[([^\]]+)\]\([^)]+\)\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|$", line.strip())
            if m:
                name, ver, lic = m.group(1).strip(), m.group(2).strip(), m.group(3).strip()
                licenses[(name, ver)] = lic
    return licenses


def lookup_registry_license(name, version):
    """Best-effort offline lookup inside local CARGO_HOME registry src or .crate cache."""
    import tarfile
    cargo_home = Path(os.environ.get("CARGO_HOME", Path.home() / ".cargo"))
    src_root = cargo_home / "registry/src"
    if src_root.is_dir():
        for idx in src_root.iterdir():
            cand = idx / f"{name}-{version}" / "Cargo.toml"
            if cand.is_file():
                try:
                    data = tomllib.loads(cand.read_text(encoding="utf-8"))
                    pkg = data.get("package", {})
                    if isinstance(pkg.get("license"), str):
                        return pkg["license"]
                    if isinstance(pkg.get("license-file"), str):
                        return f"LicenseRef-{name}"
                except Exception:
                    continue
    cache_root = cargo_home / "registry/cache"
    if cache_root.is_dir():
        for idx in cache_root.iterdir():
            crate_file = idx / f"{name}-{version}.crate"
            if crate_file.is_file():
                try:
                    with tarfile.open(crate_file, "r:gz") as tf:
                        member = tf.getmember(f"{name}-{version}/Cargo.toml")
                        raw = tf.extractfile(member).read().decode("utf-8")
                        pkg = tomllib.loads(raw).get("package", {})
                        if isinstance(pkg.get("license"), str):
                            return pkg["license"]
                        if isinstance(pkg.get("license-file"), str):
                            return f"LicenseRef-{name}"
                except Exception:
                    continue
    return None


def normalize_spdx(lic):
    if not lic or lic.lower() in ("unknown", "none", ""):
        return "NOASSERTION"
    return lic.replace("/", " OR ") if "/" in lic and " OR " not in lic and " AND " not in lic else lic


def build_data():
    cargo_toml = tomllib.loads((ROOT / "Cargo.toml").read_text(encoding="utf-8"))
    lock_bytes = (ROOT / "Cargo.lock").read_bytes()
    lock = tomllib.loads(lock_bytes.decode("utf-8"))
    lock_sha = hashlib.sha256(lock_bytes).hexdigest()
    ws_version = cargo_toml["workspace"]["package"]["version"]
    ws_license = cargo_toml["workspace"]["package"]["license"]
    workspace_members = set()
    for crate_dir in sorted((ROOT / "crates").iterdir()):
        cm = crate_dir / "Cargo.toml"
        if cm.is_file():
            workspace_members.add(tomllib.loads(cm.read_text(encoding="utf-8"))["package"]["name"])

    lic_map = load_license_map()
    packages = sorted(lock.get("package", []), key=lambda p: (p["name"], p["version"]))
    enriched = []
    for p in packages:
        name, ver = p["name"], p["version"]
        is_local = name in workspace_members and "source" not in p
        if is_local:
            lic = ws_license
        else:
            lic = lic_map.get((name, ver)) or lookup_registry_license(name, ver) or "NOASSERTION"
        checksum = p.get("checksum")
        purl = f"pkg:cargo/{name}@{ver}"
        bom_ref = f"cargo:{name}@{ver}"
        enriched.append({
            "name": name,
            "version": ver,
            "license": normalize_spdx(lic),
            "checksum": checksum,
            "purl": purl,
            "bom_ref": bom_ref,
            "local": is_local,
            "source": p.get("source"),
            "dependencies": p.get("dependencies", []),
        })

    # Resolve lockfile dependency strings to exact bom_ref values.
    by_name = {}
    for item in enriched:
        by_name.setdefault(item["name"], []).append(item)

    def resolve_dep(dep_str):
        parts = dep_str.split()
        dname = parts[0]
        if len(parts) >= 2:
            dver = parts[1]
            for cand in by_name.get(dname, []):
                if cand["version"] == dver:
                    return cand["bom_ref"]
        cands = by_name.get(dname, [])
        if len(cands) != 1 or len(parts)>1:
            raise ValueError("Ambiguous or missing dependency: "+dep_str)
        return cands[0]["bom_ref"]

    serial_hex = lock_sha[:32]
    serial_uuid = f"{serial_hex[:8]}-{serial_hex[8:12]}-5{serial_hex[13:16]}-8{serial_hex[17:20]}-{serial_hex[20:32]}"
    timestamp = DEFAULT_TIMESTAMP

    # CycloneDX 1.5
    cdx_components = []
    cdx_deps = []
    for item in enriched:
        comp = {
            "type": "library",
            "bom-ref": item["bom_ref"],
            "name": item["name"],
            "version": item["version"],
            "purl": item["purl"],
            "licenses": [{"expression": item["license"]}] if item["license"] != "NOASSERTION" else [],

        }
        if item["checksum"]:
            comp["hashes"] = [{"alg": "SHA-256", "content": item["checksum"]}]
        if item["local"]:
            comp["properties"] = [{"name": "pgchangeproof:workspace-member", "value": "true"}]
        cdx_components.append(comp)
        resolved = sorted({r for r in (resolve_dep(d) for d in item["dependencies"]) if r})
        cdx_deps.append({"ref": item["bom_ref"], "dependsOn": resolved})

    cdx_deps.append({"ref": f"pgchangeproof@{ws_version}", "dependsOn": sorted(
        item["bom_ref"] for item in enriched if item["local"])})
    cdx = {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "serialNumber": f"urn:uuid:{serial_uuid}",
        "version": 1,
        "metadata": {
            "timestamp": timestamp,
            "tools": [{"vendor": "PgChangeProof", "name": "generate_sbom.py", "version": ws_version}],
            "component": {
                "type": "application",
                "bom-ref": f"pgchangeproof@{ws_version}",
                "name": "pgchangeproof",
                "version": ws_version,
                "licenses": [{"expression": ws_license}],
                "properties": [{"name": "pgchangeproof:cargo-lock-sha256", "value": lock_sha}],
            },
        },
        "components": cdx_components,
        "dependencies": cdx_deps,
    }

    # SPDX 2.3
    def spdx_id(ref):
        return "SPDXRef-" + re.sub(r"[^A-Za-z0-9.-]", "-", ref)

    spdx_packages = [{
        "SPDXID": "SPDXRef-DOCUMENT-ROOT",
        "name": "pgchangeproof",
        "versionInfo": ws_version,
        "downloadLocation": "NOASSERTION",
        "filesAnalyzed": False,
        "licenseConcluded": ws_license,
        "licenseDeclared": ws_license,
        "copyrightText": "NOASSERTION",
        "comment": "Cargo.lock SHA-256 " + lock_sha,
    }]
    spdx_rels = [{
        "spdxElementId": "SPDXRef-DOCUMENT",
        "relationshipType": "DESCRIBES",
        "relatedSpdxElement": "SPDXRef-DOCUMENT-ROOT",
    }]
    for item in enriched:
        pid = spdx_id(item["bom_ref"])
        pkg = {
            "SPDXID": pid,
            "name": item["name"],
            "versionInfo": item["version"],
            "downloadLocation": "NOASSERTION" if item["local"] else f"https://crates.io/api/v1/crates/{item['name']}/{item['version']}/download",
            "filesAnalyzed": False,
            "licenseConcluded": item["license"],
            "licenseDeclared": item["license"],
            "copyrightText": "NOASSERTION",
            "externalRefs": [{
                "referenceCategory": "PACKAGE-MANAGER",
                "referenceType": "purl",
                "referenceLocator": item["purl"],
            }],
        }
        if item["checksum"]:
            pkg["checksums"] = [{"algorithm": "SHA256", "checksumValue": item["checksum"]}]
        spdx_packages.append(pkg)
        if item["local"]:
            spdx_rels.append({
                "spdxElementId": "SPDXRef-DOCUMENT-ROOT",
                "relationshipType": "CONTAINS",
                "relatedSpdxElement": pid,
            })
        for dep_ref in sorted({r for r in (resolve_dep(d) for d in item["dependencies"]) if r}):
            spdx_rels.append({
                "spdxElementId": pid,
                "relationshipType": "DEPENDS_ON",
                "relatedSpdxElement": spdx_id(dep_ref),
            })

    spdx = {
        "spdxVersion": "SPDX-2.3",
        "dataLicense": "CC0-1.0",
        "SPDXID": "SPDXRef-DOCUMENT",
        "name": f"pgchangeproof-{ws_version}",
        "documentNamespace": f"https://pgchangeproof.local/spdx/{ws_version}/{lock_sha[:16]}",
        "creationInfo": {
            "created": timestamp,
            "creators": [f"Tool: pgchangeproof-generate_sbom-{ws_version}"],
        },
        "packages": spdx_packages,
        "relationships": spdx_rels,
    }

    # Build docs/DEPENDENCIES.md content (external registry crates only, sorted).
    dep_lines = [
        "# Cargo dependency inventory",
        "",
        f"Resolved dependency metadata for PgChangeProof `{ws_version}`. See `Cargo.lock` (`SHA-256: {lock_sha}`) and `sbom/` for machine-readable CycloneDX 1.5 and SPDX 2.3 SBOMs.",
        "",
        "| Crate | Version | Declared license |",
        "|---|---|---|",
    ]
    for item in enriched:
        if item["local"]:
            continue
        dep_lines.append(
            f"| [{item['name']}](https://crates.io/crates/{item['name']}/{item['version']}) | {item['version']} | {item['license']} |"
        )
    dep_md = "\n".join(dep_lines) + "\n"
    return ws_version, cdx, spdx, dep_md, enriched


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", type=Path, default=ROOT / "sbom")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--update-docs", action="store_true")
    args = parser.parse_args()

    ws_version, cdx, spdx, dep_md, enriched = build_data()
    unknown = [i["bom_ref"] for i in enriched if not i["local"] and i["license"] == "NOASSERTION"]
    cdx_bytes = (json.dumps(cdx, indent=2) + "\n").encode("utf-8")
    spdx_bytes = (json.dumps(spdx, indent=2) + "\n").encode("utf-8")
    cdx_path = args.out_dir / f"pgchangeproof-{ws_version}.cdx.json"
    spdx_path = args.out_dir / f"pgchangeproof-{ws_version}.spdx.json"
    dep_path = ROOT / "docs/DEPENDENCIES.md"

    if args.check:
        ok = True
        for p, expected in [(cdx_path, cdx_bytes), (spdx_path, spdx_bytes)]:
            if not p.is_file() or p.read_bytes() != expected:
                print(f"OUT OF SYNC: {p}", file=sys.stderr)
                ok = False
        if not dep_path.is_file() or dep_path.read_bytes() != dep_md.encode("utf-8"):
            print(f"OUT OF SYNC: {dep_path}", file=sys.stderr)
            ok = False
        if unknown:
            print(f"UNKNOWN LICENSES: {unknown}", file=sys.stderr)
            ok = False
        if not ok:
            sys.exit(1)
        print(f"SBOM check OK: {len(enriched)} components, 0 unknown licenses")
        return

    args.out_dir.mkdir(parents=True, exist_ok=True)
    cdx_path.write_bytes(cdx_bytes)
    spdx_path.write_bytes(spdx_bytes)
    if args.update_docs:
        dep_path.write_bytes(dep_md.encode("utf-8"))
    print(json.dumps({
        "schema": "pgchangeproof.sbom-summary/1",
        "version": ws_version,
        "components": len(enriched),
        "unknown_licenses": unknown,
        "cdx_sha256": hashlib.sha256(cdx_bytes).hexdigest(),
        "spdx_sha256": hashlib.sha256(spdx_bytes).hexdigest(),
    }, indent=2))


if __name__ == "__main__":
    main()
