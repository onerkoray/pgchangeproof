"""Offline Playwright UI, strict CSP, and WebCrypto Ed25519 verification tests for the current app."""
import os
from pathlib import Path
import re
from playwright.sync_api import sync_playwright, expect
from release_info import VERSION

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / f"PgChangeProof-{VERSION}.html"


def assert_offline_csp(path: Path):
    html = path.read_text(encoding="utf-8")
    assert "default-src 'none'" in html, f"{path.name}: missing strict CSP"
    assert not re.search(r'<script[^>]+src=["\']https?://', html, re.I)
    assert not re.search(r'<link[^>]+href=["\']https?://', html, re.I)
    assert not re.search(r'<img[^>]+src=["\']https?://', html, re.I)
    assert not re.search(r'url\(["\']?https?://', html, re.I)


def history_tests(page, fits):
    import hashlib
    import subprocess
    import tempfile
    import history
    from test_gate import PCP

    page.click('[data-tab="history"]')
    expect(page.locator("#hist-series .hist-lane")).to_have_count(2)
    expect(page.locator("#hist-rows button")).to_have_count(8)
    page.select_option("#hist-project","orders")
    page.select_option("#hist-gate","fail")
    expect(page.locator("#hist-rows button")).to_have_count(8)
    page.locator(".hist-col").first.click()
    expect(page.locator("#hist-detail")).to_contain_text("v1.4.0")
    page.select_option("#hist-event","merge_group")
    expect(page.locator("#hist-rows")).to_contain_text("No decisions")
    page.click("#hist-reset")
    page.click("#hist-import summary")
    fits()
    with tempfile.TemporaryDirectory() as td:
        path = Path(td)
        key = path/"history.key"
        pub = path/"history.pub"
        file = path/"history.json"
        sig = path/"history.json.sig"
        subprocess.run([PCP,"keygen","--secret",key,"--public",pub],capture_output=True,check=True)
        rows = []
        for i in range(1,11):
            project = "beta" if i%2 else "alpha"
            rows.append(dict(project=project,run=str(i),attempt="1",event="merge_group" if i%2 else "pull_request",
                             origin=hashlib.sha256(project.encode()).hexdigest(),migration="a"*64,policy="b"*64,
                             decision=hashlib.sha256(str(i).encode()).hexdigest(),risks=[10,12,14],
                             states=["pass"]*3,verdict="pass"))
        doc = history.validate(dict(schema=history.SCHEMA,records=rows))
        file.write_bytes(history.canonical(doc))
        subprocess.run([PCP,"sign","--key",key,"--file",file,"--out",sig],check=True,capture_output=True)
        for element,path in (("json",file),("sig",sig),("key",pub)):
            page.set_input_files("#hist-"+element,str(path))
        page.click("#hist-verify")
        expect(page.locator("#hist-message")).to_contain_text("Verified 10")
        page.click("#hist-next")
        expect(page.locator("#hist-rows button")).to_have_count(2)
        page.click("#hist-prev")
        page.select_option("#hist-event","merge_group")
        expect(page.locator("#hist-rows button")).to_have_count(5)
        expect(page.locator("#hist-detail")).to_contain_text("Merge queue")
        file.write_bytes(file.read_bytes()+b" ")
        page.set_input_files("#hist-json",str(file))
        page.click("#hist-verify")
        expect(page.locator("#hist-message")).to_contain_text("Current data unchanged")
        expect(page.locator("#hist-rows button")).to_have_count(5)
        fits()
        page.click("#hist-lab")
        expect(page.locator("#hist-rows button")).to_have_count(8)
    page.click('[data-tab="qualification"]')


def main():
    import argparse
    ap=argparse.ArgumentParser()
    ap.add_argument("--preview",action="store_true")
    preview=ap.parse_args().preview
    assert_offline_csp(APP)
    valid_pcpe = ROOT / "qualification-recordings/docker18/accepted/evidence.pcpe"
    valid_sig = ROOT / "qualification-recordings/docker18/accepted/evidence.sig"
    wrong_sig = ROOT / "qualification-recordings/docker16/accepted/evidence.sig"

    with sync_playwright() as p:
        browser = p.chromium.launch(
            executable_path=os.getenv("CHROMIUM_BIN"),
            headless=True,
            args=["--disable-gpu", "--disable-dev-shm-usage"],
        )
        for width in (390, 1366):
            errors = []
            external = []
            page = browser.new_page(viewport={"width": width, "height": 1024})
            page.on("request", lambda req: external.append(req.url) if req.url.startswith(("http:", "https:")) else None)
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.set_default_timeout(5000)
            page.goto(APP.as_uri())
            page.evaluate("document.fonts.ready")

            import json
            def fits():
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), page.url.split("#")[-1]
            fits()
            expect(page.locator("#report .pass")).to_have_count(3)
            page.click('#home-order [data-order="rejected"]')
            expect(page.locator("#report .fail")).to_have_count(3)
            page.click("#open-report")
            expect(page.locator("#ci-cards .badge.fail")).to_have_count(3)
            with page.expect_download() as download:
                page.click("#save-report")
            expected = (ROOT/"docs/matrix-240.jsonl").read_text().splitlines()
            assert json.loads(download.value.path().read_bytes()) == json.loads(expected[1])
            page.click('#routes a[href="#demo"]')
            fits()
            page.click("#advance")
            expect(page.locator("#demo-feedback")).to_contain_text("still open")
            page.click("#advance")
            expect(page.locator("#demo-badge")).to_have_text("Pass")
            page.locator("#limit").fill("24")
            expect(page.locator("#demo-badge")).to_have_text("Blocked")
            page.locator("#limit").fill("25")
            expect(page.locator("#demo-badge")).to_have_text("Pass")
            page.click('#demo-order [data-order="rejected"]')
            page.click("#advance")
            page.locator("#limit").fill("100")
            expect(page.locator("#demo-badge")).to_have_text("Blocked")
            expect(page.locator("#demo-results")).to_contain_text("23502")
            fits()
            page.click("#reset-demo")
            expect(page.locator("#limit")).to_have_value("49")
            page.click('#routes a[href="#docs"]')
            expect(page.locator("#guide-links a")).to_have_count(24)
            for index in range(24):
                page.locator("#guide-links a").nth(index).click()
                expect(page.locator("#guide-text h1")).to_be_visible()
                fits()
            page.locator("#doc-query").fill("no-such-guide")
            expect(page.locator("#guide-links")).to_contain_text("No matching")
            page.locator("#doc-query").fill("23502")
            page.locator("#guide-links a").first.click()
            expect(page.locator("#guide-text h1")).to_have_text("Rehearse your first migration")
            with page.expect_download() as download:
                page.click("#save-md")
            assert download.value.path().read_bytes() == (ROOT/"docs/START.md").read_bytes()
            page.locator("#doc-query").fill("")
            page.click('#routes a[href="#home"]')
            page.click('#home-order [data-order="accepted"]')
            page.click("#open-report")
            expect(page.locator("#ci-cards .badge.pass")).to_have_count(3)
            page.click('[data-tab="recovery"]')
            failover = json.loads((ROOT/"docs/failover-240.json").read_bytes())
            for index, version in enumerate(failover["results"]):
                page.select_option("#rec-fo-server", str(index))
                expect(page.locator("#rec-fo-rows tr")).to_have_count(12)
                for row, fault in enumerate(version["summary"]):
                    expect(page.locator("#rec-fo-rows tr").nth(row)).to_contain_text(f'{fault["worst_ms"]/1000:.2f} s')
                expect(page.locator("#rec-fo-summary")).to_contain_text(f'{sum(t["acknowledged"] for t in version["trials"]):,}')
                expect(page.locator("#rec-fo-image")).to_have_text(version["trials"][0]["image_sha256"])
                fits()
            with page.expect_download() as fo_download:
                page.click("#rec-fo-export")
            assert json.loads(fo_download.value.path().read_bytes()) == failover
            quorum = json.loads((ROOT/"docs/quorum-230.json").read_bytes())
            expect(page.locator("#rec-q-head")).to_have_text(quorum["journal"]["head_sha256"])
            expect(page.locator("#rec-journal")).to_contain_text("10 minutes")
            for i, trial in enumerate(quorum["results"]):
                expect(page.locator(f"#rec-q{i}")).to_contain_text(f'{trial["stop_to_write_us"]/1000:.3f} ms')
            with page.expect_download() as q_download:
                page.click("#rec-q-export")
            assert json.loads(q_download.value.path().read_bytes()) == quorum
            partition = json.loads((ROOT/"docs/partition-230.json").read_bytes())
            for index, result in enumerate(partition["results"]):
                page.select_option("#rec-vm-server", str(index))
                expect(page.locator("#rec-vm-sha")).to_have_text(result["sha256"])
                expect(page.locator("#rec-vm-switch")).to_contain_text(f'{result["first_ack_us"]/1000000:.3f} s')
                expect(page.locator("#rec-vm-ledger")).to_contain_text(f'{result["rows"]:,}')
                fits()
            with page.expect_download() as vm_download:
                page.click("#rec-vm-export")
            assert json.loads(vm_download.value.path().read_bytes()) == partition
            ha = json.loads((ROOT/"docs/ha-210.json").read_bytes())
            for index, version in enumerate(ha["results"]):
                page.select_option("#rec-ha-server", str(index))
                for profile in version["profiles"]:
                    expect(page.locator("#rec-"+profile["profile"])).to_contain_text(f'{profile["max_us"]/1000:.3f} ms')
                expect(page.locator("#rec-comparison")).to_contain_text(f'{version["faster_cutovers"]} / 8')
                expect(page.locator("#rec-ha-digest")).to_have_text(version["sha256"])
                fits()
            with page.expect_download() as export_ha:
                page.click("#rec-ha-export")
            assert json.loads(export_ha.value.path().read_bytes()) == ha
            report = json.loads((ROOT/"docs"/("canary-240.json" if preview else "recovery-240.json")).read_bytes())
            incident = json.loads((ROOT/"docs/incident-200.json").read_bytes())
            experiments = json.loads((ROOT/"docs/promotion-200.json").read_bytes())
            if preview:
                expect(page.locator(".preview-banner")).to_contain_text("24-hour qualification pending")
            expect(page.locator("#rec-traces button")).to_have_count(3)
            for metric in ("median_p95_us","worst_p95_us","updates","wal_bytes","checkpoints","autovacuum","runner_peak_kib","postmaster_peak_kib"):
                page.select_option("#rec-metric",metric)
                for i,row in enumerate(report["results"]):
                    trace = page.locator("#rec-traces button").nth(i)
                    expect(trace.locator("i")).to_have_count(len(row["hours"]))
                    trace.click()
                    expect(page.locator("#rec-server")).to_contain_text(row["postgres"])
                    expect(page.locator("#rec-incident")).to_contain_text(f'{incident["results"][i]["recovered_updates"]:,}')
                    expect(page.locator("#rec-ledger")).to_contain_text(f'{incident["results"][i]["blocks_checked"]:,}')
                    expect(page.locator("#rec-trials")).to_contain_text(f'{experiments["results"][i]["settings"][0]["max_us"]/1000:.3f} ms')
                    expect(page.locator("#rec-summary")).to_contain_text(f'{row["updates"]:,}')
                    fits()
            if not preview: page.locator("#rec-hour").press("Home")
            expect(page.locator("#rec-clock")).to_have_text("1")
            if not preview: page.locator("#rec-hour").press("End")
            expect(page.locator("#rec-clock")).to_have_text(str(len(row["hours"])))
            for trial in row["drills"]:
                page.select_option("#rec-round",str(trial["round"]))
                for target,field in (("lag","catchup_us"),("backup","logical_restore_us"),("restore","timestamp_us")):
                    expect(page.locator("#rec-"+target)).to_contain_text(f'{trial[field]/1000:.3f} ms')
                fits()
            page.click("#panel-recovery summary")
            expect(page.locator("#rec-proof")).to_contain_text(report["set_sha256"])
            fits()
            with page.expect_download() as download:
                page.click("#rec-download")
            assert json.loads(download.value.path().read_bytes()) == report
            page.click('[data-tab="endurance"]')
            endurance = json.loads((ROOT/"docs/endurance-190.json").read_bytes())
            traces = page.locator("#dur-traces .dur-row")
            expect(traces).to_have_count(3)
            for metric in ("latency","tail","tps","wal_bytes","autovacuum","checkpoints","dead_estimate","space"):
                page.select_option("#dur-metric",metric)
                bars = 101 if metric=="space" else 60
                for i,row in enumerate(endurance["results"]):
                    expect(traces.nth(i).locator("i")).to_have_count(bars)
                    traces.nth(i).click()
                    expect(page.locator("#dur-server")).to_contain_text(row["postgres"])
                    expect(page.locator("#dur-cycles")).to_contain_text(f'{row["recovery"][0]["ready_us"]/1000:.3f} ms')
                    expect(page.locator("#dur-summary")).to_contain_text(f'{row["transactions"]:,}')
                    fits()
                page.locator("#dur-time").press("Home")
                expect(page.locator("#dur-clock")).to_have_text("0:00" if bars==101 else "0:30")
                page.locator("#dur-time").press("End")
                expect(page.locator("#dur-clock")).to_have_text("25:00" if bars==101 else "30:00")
            page.click("#panel-endurance summary")
            expect(page.locator("#dur-proof")).to_contain_text(endurance["set_sha256"])
            fits()
            with page.expect_download() as endurance_file:
                page.click("#dur-download")
            assert json.loads(endurance_file.value.path().read_bytes()) == endurance
            page.click('[data-tab="contention"]')
            review = json.loads((ROOT/"docs/contention-180.json").read_bytes())
            for clients in (8,32,64):
                page.click(f'[data-clients="{clients}"]')
                for percent in (25,50):
                    page.select_option("#mix-write",str(percent))
                    for i,row in enumerate(review["results"]):
                        group = next(g for g in row["groups"] if g["clients"]==clients and g["writers"]==clients*percent//100)
                        button = page.locator(".mix-trace").nth(i)
                        button.click()
                        expect(button).to_contain_text(f'{group["write"]["p95_us"]/1000:.3f} ms')
                        expect(page.locator("#mix-server")).to_contain_text(row["postgres"])
                        expect(page.locator("#mix-locks")).to_contain_text("40P01")
                        fits()
            page.select_option("#mix-rank","p99_us")
            with page.expect_download() as export:
                page.click("#mix-download")
            assert json.loads(export.value.path().read_bytes()) == review
            page.click('[data-tab="stress"]')
            expected_stress = json.loads((ROOT/"docs/stress-170.json").read_bytes())
            for tier,clients in enumerate((8,32,64)):
                page.click(f'[data-readers="{clients}"]')
                for phase in ("control","restored","index_loss"):
                    page.select_option("#stress-phase",phase)
                    for metric in ("p50_us","p99_us","p95_us","qps"):
                        page.select_option("#stress-metric",metric)
                        fits()
                    for i,db in enumerate(expected_stress["results"]):
                        page.locator(".stress-trace").nth(i).click()
                        expect(page.locator("#stress-server")).to_contain_text(db["postgres"])
                        expect(page.locator("#stress-detail")).to_contain_text(f"{clients} of {clients}")
                        if phase=="index_loss":
                            expect(page.locator("#stress-advice")).to_contain_text("composite lookup")
                        fits()
            with page.expect_download() as stress_file:
                page.click("#stress-download")
            assert json.loads(stress_file.value.path().read_bytes()) == expected_stress
            history_tests(page, fits)
            expect(page.locator("#ci-cards .lat-line")).to_have_count(6)
            page.locator('[data-trial="rejected"]').click()
            expect(page.locator("#ci-cards .badge.fail")).to_have_count(3)
            expect(page.locator("#ci-cards")).to_contain_text("23502")
            page.locator("#ci-cards .ci-advice summary").first.click()
            expect(page.locator("#ci-cards .ci-advice").first).to_contain_text("Backfill")
            page.locator("#panel-qualification .ci-foot summary").click()
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
            page.locator("#ci-cards button").first.click()
            expect(page.locator("#cat-body tr")).to_have_count(1)
            page.locator("#cat-milestone").select_option(index=0)
            page.locator("#cat-search").fill("")
            page.locator('[data-tab="calibration"]').click()
            expect(page.locator("#cal-grid article")).to_have_count(3)
            expect(page.locator("#cal-grid")).to_contain_text("Index Only Scan")
            expect(page.locator("#cal-grid")).to_contain_text("Seq Scan")
            expect(page.locator("#cal-grid .badge.fail")).to_have_count(3)
            page.locator("#cal-floor").select_option("5000")
            expect(page.locator("#cal-grid .badge.fail")).to_have_count(0)
            page.locator("#cal-floor").select_option("2000")
            expect(page.locator("#cal-grid .badge.fail")).to_have_count(3)
            page.locator("#cal-floor").select_option("1000")
            page.locator("#cal-slot").select_option("0")
            page.locator("#cal-run").select_option("5")
            expect(page.locator("#cal-grid")).to_contain_text("Measured plan · run 5")
            for case in ["serial", "control", "isolated", "index_loss", "delay"]:
                page.locator("#cal-case").select_option(case)
                for query in ["primary", "basket", "recent", "orders"]:
                    page.locator("#cal-query").select_option(query)
                    assert page.locator("#cal-grid article").count()==3
                    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
            expect(page.locator("#cal-grid .badge.fail")).to_have_count(3)
            page.locator('[data-tab="analysis"]').click()
            assert page.locator("#review-grid article").count()==3
            expect(page.locator("#review-result")).to_contain_text("Blocked")
            assert "Index Scan" in page.locator("#review-grid").inner_text()
            assert "Seq Scan" in page.locator("#review-grid").inner_text()
            assert "65 / 100" in page.locator("#review-grid").inner_text()
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
            page.locator("#review-risk").fill("65")
            expect(page.locator("#review-result")).to_contain_text("Eligible")
            page.locator("#review-case").select_option("native/data_loss")
            expect(page.locator("#review-grid")).to_contain_text("failed")
            expect(page.locator("#review-grid")).to_contain_text("Rows fail")
            for i in range(13):
                page.locator("#review-case").select_option(index=i)
                assert page.locator("#review-grid article").count()==3
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
            page.locator('[data-tab="overview"]').click()
            # Overview, lint and installation
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), f"overview overflow {width}"
            for i in range(page.locator("#lint-tabs button").count()):
                page.locator("#lint-tabs button").nth(i).click()
            for i in range(page.locator("#install-tabs button").count()):
                page.locator("#install-tabs button").nth(i).click()
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), f"overview tabs overflow {width}"

            page.evaluate("window.scrollTo(0,0)")
            if os.getenv("SCREEN_DIR"):
                page.screenshot(path=str(Path(os.environ["SCREEN_DIR"])/f"app-{width}.png"), full_page=True)
            # Tab 2: Live simulator
            page.locator('[data-tab="simulator"]').click()
            assert "Merge allowed" in page.locator("#sim-verdict").inner_text()
            assert page.locator("#sim-cards article").count() == 3
            page.locator("[data-p95='7000']").click()
            assert page.locator('#sim-cards .line .badge.fail').count() == 1
            assert "Merge blocked" in page.locator("#sim-verdict").inner_text()
            assert page.locator("#sim-verdict").inner_text().endswith("1")
            page.locator("#policy-reset").click()
            assert "Merge allowed" in page.locator("#sim-verdict").inner_text()
            page.locator("#sim-runtimes button[data-rt='native']").click()
            assert "Merge blocked" in page.locator("#sim-verdict").inner_text()
            assert page.locator("#sim-verdict").inner_text().endswith("3")
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), f"sim overflow {width}"

            # Tab 3: 323 catalogue & WebCrypto Ed25519 verifier
            page.locator('[data-tab="verifier"]').click()
            assert page.locator("#cat-body tr").count() == 323
            page.locator("#cat-search").fill("docker18/accepted")
            assert page.locator("#cat-body tr").count() >= 1

            # Valid .pcpe + matching .sig verified by native WebCrypto Ed25519
            page.set_input_files("#pcpe-input", str(valid_pcpe))
            page.set_input_files("#sig-input", str(valid_sig))
            status_box = page.locator("#pcpe-status")
            expect(status_box).to_have_class(re.compile(r"\bpass\b"))
            expect(status_box).to_contain_text("Ed25519 signature verified")
            expect(status_box).to_contain_text(__import__("json").loads((ROOT/f"keys/evidence-{VERSION}.pub").read_bytes())["key_id"])

            import json
            trust=json.loads((ROOT/f"keys/evidence-{VERSION}.json").read_bytes())
            trust["keys"][0]["active"]=False
            page.set_input_files("#pub-input", {"name":"revoked.json","mimeType":"application/json","buffer":json.dumps(trust).encode()})
            expect(status_box).to_have_class(re.compile(r"\bfail\b"))
            page.set_input_files("#pub-input",str(ROOT/f"keys/evidence-{VERSION}.pub"))
            expect(status_box).to_have_class(re.compile(r"\bpass\b"))
            page.locator("#cat-search").fill("")
            page.locator("#cat-milestone").select_option(VERSION)
            assert page.locator("#cat-body tr").count()==6
            # Mismatched PG16 signature on PG18 bundle -> fail closed
            page.set_input_files("#sig-input", str(wrong_sig))
            expect(status_box).to_have_class(re.compile(r"\bfail\b"))

            # Tampered 1-byte archive -> fail closed
            raw = valid_pcpe.read_bytes()
            page.set_input_files("#sig-input", str(valid_sig))
            page.set_input_files("#pcpe-input", {"name": "tampered.pcpe", "mimeType": "application/octet-stream", "buffer": raw[:-1] + bytes([raw[-1] ^ 1])})
            expect(status_box).to_have_class(re.compile(r"\bfail\b"))
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), f"verifier overflow {width}"

            # Tab 4: Keyring, 53 preflight checks, SBOM
            page.locator('[data-tab="provenance"]').click()
            assert page.locator("#keyring-list .item").count() == 1
            assert page.locator("#preflight-list .item").count() == 53
            total_sbom = page.locator("#sbom-body tr").count()
            assert total_sbom >= 140
            page.locator("#sbom-search").fill("ed25519")
            filtered = page.locator("#sbom-body tr").count()
            assert 1 <= filtered < total_sbom
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), f"provenance overflow {width}"

            # Dark mode
            page.click("#theme")
            assert page.locator("html").get_attribute("data-theme") == "dark"
            assert not errors, errors
            assert not external, external
            page.close()
            print(f"{width} px: quorum and journal, VM partition and ledger, paired HA profiles, signed digest, HA export, soak window, replication, PITR, endurance, WAL space, recovery, mixed workload, lock outcomes, stress metrics, risk advice, JSON export, project filters, signed history, pagination, tamper rejection, homepage, decision export, guided replay, 24 guides, Markdown export, CI admission, workload calibration, plan selection, overview/lint, simulator, 323 catalogue, WebCrypto Ed25519 valid/revoked/custom key/mismatch/tamper, zero network requests, keyring, 53 gate results, {total_sbom} SBOM rows (filtered={filtered}) and dark mode passed")
        browser.close()


if __name__ == "__main__":
    main()
