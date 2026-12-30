"""Project candidate SQL onto reviewed fixture and contracts. No imports from candidate."""
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]


def stage(candidate, destination):
    changes = candidate / "changes"
    if candidate.is_symlink() or changes.is_symlink() or not changes.is_dir():
        raise ValueError("missing migration directory")
    steps = sorted(changes.iterdir())
    if not 1 <= len(steps) <= 16:
        raise ValueError("expected 1 to 16 migrations")
    template = ROOT / "examples/ledger"
    plan = json.loads((template / "safe.json").read_bytes())
    names = {plan["fixture"], plan["probe"]}
    for item in plan["contracts"]:
        names.add(item["file"])
        if "after_file" in item:
            names.add(item["after_file"])
    destination.mkdir(mode=0o700)
    for name in names:
        (destination / name).write_bytes((template / name).read_bytes())
    plan["migration"] = []
    for number, path in enumerate(steps, 1):
        if (not re.fullmatch(f"{number:03d}_[a-z][a-z0-9_]{{0,59}}[.]sql", path.name)
                or path.is_symlink() or not path.is_file()
                or not 0 < path.stat().st_size <= 1048576):
            raise ValueError("invalid migration entry")
        data = path.read_bytes()
        if not data.strip() or b'\0' in data:
            raise ValueError("invalid migration data")
        (destination / path.name).write_bytes(data)
        plan["migration"].append(path.name)
    (destination / "plan.json").write_bytes((json.dumps(plan, indent=2) + "\n").encode("utf-8"))


if __name__ == "__main__":
    try:
        stage(Path(sys.argv[1]), Path(sys.argv[2]))
    except (OSError, ValueError, IndexError):
        sys.exit("Staging failed. Check the changes directory and destination.")
