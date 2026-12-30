"""Check an unsigned Linux package against a signed day before a signing handoff."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import daily_assess
from promote import ROOT, VERSION, require, sha, unpack
from stress_review import read, unique

GNU = "x86_64-unknown-linux-gnu"


def candidate_digest(path, pin):
    raw = read(path, 128 * 1024**2)
    require(sha(raw) == pin)
    _, manifest = unpack(raw, GNU)
    return manifest["binary_sha256"]


def compare(candidate, recorded, assessment):
    for digest in (candidate, recorded):
        require(isinstance(digest, str) and re.fullmatch("[0-9a-f]{64}", digest))
    require(assessment["daily_profile"] is True and assessment["minutes"] == 1440)
    require(assessment["criteria_sha256"] == sha(read(ROOT / "ops/acceptance.json", 8192)))
    same = candidate == recorded
    passed = assessment["accepted"] is True
    return dict(schema="pgchangeproof.campaign-match/1", engine=VERSION, admission=False,
                candidate_binary_sha256=candidate, campaign_binary_sha256=recorded,
                same_binary=same, limits_passed=passed, matched_and_passed=same and passed)


def review(args):
    candidate = candidate_digest(args.candidate, args.candidate_sha256)
    binding = json.loads(read(args.run / "binding.json", 8192), object_pairs_hook=unique)
    recorded = binding["binary_sha256"]
    require(binding["engine"] == VERSION and isinstance(recorded, str))
    # Replay the pinned journal and the detached signature even on a mismatch.
    assessment = daily_assess.assess(args.run, args.key_sha256, cli=args.verifier,
                                     bound_binary=recorded)
    return compare(candidate, recorded, assessment)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--candidate-sha256", required=True)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--key-sha256", required=True)
    parser.add_argument("--verifier", type=Path, required=True)
    try:
        result = review(parser.parse_args())
    except (ValueError, OSError, TypeError, KeyError, IndexError, OverflowError, RuntimeError,
            EOFError, zipfile.BadZipFile, subprocess.SubprocessError):
        parser.exit(3, "Invalid candidate, campaign, policy, verifier or pin.\n")
    print(json.dumps(result, indent=2, sort_keys=True))
    sys.exit(0 if result["matched_and_passed"] else 1)
