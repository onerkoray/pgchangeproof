"""Start three disposable Linux endurance labs. Never accept a DSN or existing cluster."""
import argparse
from contextlib import ExitStack
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
MAJORS = (16,17,18)


def tools(major):
    path = Path(os.environ[f"PG{major}_BIN"]).resolve(strict=True)
    for name in ("postgres","pg_ctl","initdb"):
        binary = path/name
        if not binary.is_file() or not os.access(binary,os.X_OK):
            raise ValueError("Missing binary")
    return str(path)+os.pathsep+os.environ["PATH"]


def stop(children):
    for child in children:
        if child.poll() is None:
            child.send_signal(signal.SIGINT)
    for child in children:
        child.wait()


def collect(out, seconds):
    paths = {pg:tools(pg) for pg in MAJORS}
    cli = Path(os.environ["PCP_BIN"]).resolve(strict=True)
    if shutil.disk_usage(out.parent).free < 768*1024**2:
        raise ValueError("Low storage")
    out.mkdir(mode=0o700)
    work = out/"workload"
    work.mkdir(mode=0o700)
    children = []
    pending = {pg for pg in MAJORS if seconds >= 1800}
    space = out/"space"
    if pending:
        space.mkdir(mode=0o700)
    started = time.monotonic()
    with ExitStack() as stack:
        try:
            for pg in MAJORS:
                directory = out/f"scratch{pg}"
                directory.mkdir(mode=0o700)
                output = stack.enter_context((work/f"pg{pg}.json").open("xb"))
                cmd = [cli,"endurance","--pg",str(pg),"--scratch",directory,"--seconds",str(seconds)]
                children.append(subprocess.Popen(cmd,stdout=output,env=dict(os.environ,PATH=paths[pg]),
                                                 start_new_session=True))
            while True:
                if any(child.poll() not in (None,0) for child in children):
                    raise ValueError("Failed collector")
                now = time.monotonic()-started
                if pending and now >= 120:
                    for pg in sorted(pending):
                        output = stack.enter_context((space/f"pg{pg}.json").open("xb"))
                        cmd = [sys.executable,"-I",ROOT/"scripts/wal_watch.py","--pg",str(pg),
                               "--scratch",out/f"scratch{pg}"]
                        children.append(subprocess.Popen(cmd,stdout=output,start_new_session=True))
                    pending.clear()
                if not pending and all(c.poll()==0 for c in children):
                    break
                if now > seconds+240 or shutil.disk_usage(out).free < 128*1024**2:
                    raise ValueError("Storage or time limit")
                time.sleep(1)
        finally:
            stop(children)
    for pg in MAJORS:
        (out/f"scratch{pg}").rmdir()
    (out/"COMPLETE").write_text(str(seconds)+"\n",encoding="ascii")


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True,help="New directory on the target volume")
    parser.add_argument("--seconds",type=int,default=1800)
    a = parser.parse_args()
    if a.seconds < 30 or a.seconds > 7200 or a.seconds % 30:
        parser.error("Use 30 to 7200 seconds in 30-second increments")
    def interrupt(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM,interrupt)
    os.umask(0o077)
    try:
        collect(a.out,a.seconds)
    except KeyboardInterrupt:
        parser.exit(130,"Interrupted. Discard incomplete output.\n")
    except (ValueError, KeyError, OSError, subprocess.SubprocessError):
        parser.exit(4,"Collection failed. Check tools, free space and the new output directory.\n")
    print("Three labs completed. Verify and sign the recordings separately.")
