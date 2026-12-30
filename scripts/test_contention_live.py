"""Check wrong-major handling, graceful interruption and cleanup on a disposable Linux cluster."""
import argparse
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import time

from contention_review import CLI


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def ready(root):
    for p in root.glob("*/data/postmaster.pid"):
        try:
            if "ready" in p.read_text():
                return True
        except FileNotFoundError:
            pass
    return False


def run(major, interrupt):
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        target = major if interrupt else (17 if major == 16 else 16)
        cmd = [CLI, "contention", "--pg", str(target), "--rows", "100000",
               "--hold-seconds", "3", "--operations", "64"]
        with subprocess.Popen(cmd,env=dict(os.environ,TMPDIR=work),
                              stdout=subprocess.PIPE,stderr=subprocess.PIPE) as p:
            if interrupt:
                deadline = time.monotonic()+80
                while not ready(root):
                    require(p.poll() is None and time.monotonic() < deadline, "startup")
                    time.sleep(.02)
                p.send_signal(signal.SIGINT)
            out, error = p.communicate(timeout=100)
        require(p.returncode == (130 if interrupt else 4), "exit")
        require(not out and work.encode() not in error and b"UPDATE " not in error, "message")
        require(not list(root.iterdir()), "leftover cluster")
        print(f"PG{major} {'interrupt' if interrupt else 'wrong major'} exit={p.returncode} empty=true")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pg", type=int, required=True, choices=(16,17,18))
    args = ap.parse_args()
    run(args.pg, False)
    run(args.pg, True)
