"""Check failure cleanup on Linux with the selected major's tools on PATH."""
import argparse
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import time

from endurance_review import CLI


def check(condition):
    if not condition:
        raise RuntimeError("Endurance cleanup or redaction check failed")


def loaded(parent):
    for events in parent.glob(".tmp*/events"):
        try:
            if "checkpoint complete" in events.read_text():
                return True
        except FileNotFoundError:
            pass
    return False


def probe(scratch, major, interrupt):
    target = major if interrupt else (17 if major == 16 else 16)
    with tempfile.TemporaryDirectory(dir=scratch) as td:
        parent = Path(td)
        sentinel = parent/"preserve"
        sentinel.write_bytes(b"unchanged")
        cmd = [CLI,"endurance","--scratch",parent,"--pg",str(target),"--seconds","30"]
        with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
            if interrupt:
                deadline = time.monotonic()+60
                while not loaded(parent):
                    check(child.poll() is None and time.monotonic()<deadline)
                    time.sleep(.05)
                time.sleep(2)
                child.send_signal(signal.SIGINT)
            stdout,error = child.communicate(timeout=105)
        check(child.returncode == (130 if interrupt else 4))
        check(not stdout and os.fsencode(td) not in error and b"UPDATE " not in error)
        check(list(parent.iterdir()) == [sentinel] and sentinel.read_bytes()==b"unchanged")
        if not interrupt:
            check(b"version mismatch" in error)
        print(f"PG{major} {'interrupt' if interrupt else 'wrong major'} exit={child.returncode} scoped=true")


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scratch",type=Path,required=True)
    parser.add_argument("--pg",type=int,choices=(16,17,18),required=True)
    a = parser.parse_args()
    for interrupt in (False, True):
        probe(a.scratch,a.pg,interrupt)
