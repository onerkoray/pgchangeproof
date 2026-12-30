"""Reject personal paths, email addresses and private material before packaging."""
from pathlib import Path
import gzip
import io
import re
import sys
import tarfile
import zipfile

SKIP = {".git", "target", ".venv", ".tools", "runs", "__pycache__", ".pytest_cache"}
PATH = re.compile(rb"(?i)(?:[a-z]:[\\/]+(?:users|documents and settings)[\\/]+|[/\\](?:users|home|workspace|private/var/folders)[/\\]+)[^/\\\s\x00]{1,128}")
ROOT_HOME = re.compile(rb"(?<![\w./-])/root/\.?[a-z0-9_-]{2,64}/")
NUMERIC_REPOSITORY = re.compile(rb"api\.github\.com/(?:repositories|user)/[0-9]{3,}")
EMAIL = re.compile(rb"[\w.+-]{1,64}@[a-zA-Z0-9.-]{1,180}\.[a-zA-Z]{2,24}\b")
KEY = re.compile(rb'(?i)"seed_b64"\s*:\s*"[a-z0-9+/]{40}|-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----')
FORBIDDEN = {".key", ".pem", ".pfx", ".p12", ".log", ".pyc", ".pdb", ".dmp", ".dump", ".env"}


def inspect_bytes(name, data, depth=0, budget=None):
    if budget is None:
        budget = [512 * 1024**2]
    if depth > 4 or len(data) > 128 * 1024**2:
        raise ValueError("oversized member")
    p = Path(name)
    if p.suffix.lower() in FORBIDDEN or p.name.lower().startswith(".env") or p.name in {".DS_Store", "Thumbs.db"}:
        raise ValueError("local-only file")
    if name.endswith(".zip") or data.startswith(b"PK\x03\x04"):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for item in z.infolist():
                budget[0] -= item.file_size
                if budget[0] < 0 or item.file_size > 128 * 1024**2:
                    raise ValueError("archive budget exceeded")
                inspect_bytes(item.filename, z.read(item), depth+1, budget)
            for part in [z.comment, *(i.comment + i.extra for i in z.infolist())]:
                if part:
                    scan(part)
    elif data.startswith((b"\x1f\x8b",b"BZh",b"\xfd7zXZ")) or data[257:262] == b"ustar":
        inspect_stream(name, data, depth, budget)
    else:
        scan(data)
    scan(name.encode())


def inspect_stream(name, data, depth, budget):
    """Open tar archives and single gzip members with the same limits as ZIP files."""
    try:
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            for item in tar:
                if item.uid or item.gid or item.uname not in ("","root") or item.gname not in ("","root"):
                    raise ValueError("archive owner")
                scan((item.name+"\n"+item.linkname).encode())
                if item.isfile():
                    budget[0] -= item.size
                    if budget[0] < 0 or item.size > 128 * 1024**2:
                        raise ValueError("archive budget exceeded")
                    inspect_bytes(item.name, tar.extractfile(item).read(), depth+1, budget)
        return
    except tarfile.ReadError:
        pass
    if not data.startswith(b"\x1f\x8b"):
        raise ValueError("unsupported archive")
    with gzip.open(io.BytesIO(data)) as stream:
        plain = stream.read(128 * 1024**2 + 1)
    budget[0] -= len(plain)
    if budget[0] < 0:
        raise ValueError("archive budget exceeded")
    inspect_bytes(name+"#gunzip", plain, depth+1, budget)


def scan(data):
    # Preserve binary boundaries. Removing every NUL joins unrelated PE instructions.
    scan_text(data)
    if b"\x00" in data:
        for part in re.finditer(rb"(?:[ -~]\x00){5,}", data):
            scan_text(part[0][::2])


def scan_text(raw):
    if PATH.search(raw):
        raise ValueError("local path")
    if ROOT_HOME.search(raw):
        raise ValueError("local path")
    if NUMERIC_REPOSITORY.search(raw):
        raise ValueError("account identifier")
    if KEY.search(raw):
        raise ValueError("private key material")
    for at in re.finditer(b"@", raw):
        if EMAIL.search(raw, max(0,at.start()-64), at.start()+208):
            raise ValueError("email address")


def audit(root):
    count = 0
    for f in [root] if root.is_file() else sorted(root.rglob("*")):
        if SKIP.intersection(f.relative_to(root).parts):
            continue
        if f.is_symlink():
            raise ValueError("symbolic link")
        if f.is_file():
            inspect_bytes(f.name if f == root else f.relative_to(root).as_posix(), f.read_bytes())
            count += 1
    return count


if __name__ == "__main__":
    print("Privacy checks passed for", audit(Path(sys.argv[1] if len(sys.argv)>1 else ".")), "files")
