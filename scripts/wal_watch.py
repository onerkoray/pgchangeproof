"""Sample WAL segment file metadata on a private, running endurance lab. Never read WAL contents."""
import argparse
import json
import os
from pathlib import Path
import re
import stat
import time


def private(path):
    s = path.lstat()
    if not stat.S_ISDIR(s.st_mode) or s.st_uid != os.getuid() or s.st_mode & 0o077:
        raise ValueError("Expected private scratch directory")
    return s.st_dev, s.st_ino


def locate(parent, major):
    private(parent)
    labs = list(parent.iterdir())
    if len(labs) != 1 or not labs[0].name.startswith(".tmp"):
        raise ValueError("Expected one active lab")
    lab = labs[0]
    # A private parent protects the temporary wrapper even with a permissive umask.
    st = lab.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o022:
        raise ValueError("Expected an owned lab directory")
    data = lab/"data"
    private(data)
    if (data/"PG_VERSION").read_text().strip() != str(major):
        raise ValueError("Wrong server")
    return data/"pg_wal"


def sample(path, identity):
    # Segment creation and recycling can race a directory listing. Retry unstable views.
    def scan():
        if private(path) != identity:
            raise ValueError("Lab changed")
        result = {}
        for f in path.iterdir():
            if not re.fullmatch("[0-9A-F]{24}", f.name):
                continue
            info = f.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_size != 16*1024**2:
                raise ValueError("Unexpected WAL segment")
            result[f.name] = info.st_blocks*512
        return result
    for _ in range(12):
        try:
            a = scan()
            if a and a == scan():
                return dict(segments=len(a), logical_bytes=len(a)*16*1024**2,
                            allocated_bytes=sum(a.values()))
        except FileNotFoundError:
            pass
        time.sleep(.05)
    raise ValueError("Unstable WAL observation")


def observe(parent, major, intervals):
    path = locate(parent, major)
    identity = private(path)
    start = time.monotonic_ns()
    frames = []
    for i in range(intervals+1):
        target = start + i*15_000_000_000
        time.sleep(max(0,(target-time.monotonic_ns())/1e9))
        row = sample(path,identity)
        frames.append(dict(elapsed_us=(time.monotonic_ns()-start)//1000,**row))
    return dict(schema="pgchangeproof.wal-space/1", major=major, interval_seconds=15, frames=frames)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scratch",type=Path,required=True)
    parser.add_argument("--pg",type=int,choices=(16,17,18),required=True)
    parser.add_argument("--intervals",type=int,default=100)
    args = parser.parse_args()
    if not 1 <= args.intervals <= 480:
        parser.error("Expected 1 to 480 intervals")
    try:
        print(json.dumps(observe(args.scratch,args.pg,args.intervals),sort_keys=True))
    except (OSError,ValueError):
        parser.exit(4,"No stable private WAL sample available.\n")
