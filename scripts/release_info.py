"""Single source for the version that current lab tools record and accept."""
from pathlib import Path
import tomllib

ROOT = Path(__file__).resolve().parents[1]
VERSION = tomllib.loads((ROOT/"Cargo.toml").read_text(encoding="utf-8"))["workspace"]["package"]["version"]
# Signed journals from these engines remain valid for diagnostic replay. Only VERSION can qualify a day.
JOURNAL_ENGINES = ("2.3.0", VERSION)
