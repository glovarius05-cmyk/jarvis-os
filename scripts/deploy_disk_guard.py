"""Read-only space check for the direct-host deployer. No files are opened for writing."""
import os
from pathlib import Path
import stat
import subprocess
import sys

MIB = 1024 ** 2
GIB = 1024 ** 3
LOCAL = (".venv", ".env", "runtime-bin", ".cutover")


def estimate_tree(path, block):
    """Logical size rounded up per entry. Never traverse symlinks or read file contents."""
    pending = [path]
    size = nodes = 0
    while pending:
        item = pending.pop()
        info = item.lstat()
        mode = info.st_mode
        if stat.S_ISDIR(mode):
            pending.extend(item.iterdir())
        elif not (stat.S_ISREG(mode) or stat.S_ISLNK(mode)):
            raise ValueError("cannot size unexpected filesystem entry")
        size += max(1, (info.st_size + block - 1) // block) * block
        nodes += 1
    return size, nodes


def estimate_source(checkout, revision, block):
    listing = subprocess.check_output(["git", "-C", str(checkout), "ls-tree", "-r", "-t",
                                      "-l", "-z", revision])
    if not listing.endswith(b"\x00"):
        raise ValueError("incomplete or empty Git tree listing")
    size = nodes = 0
    for entry in listing[:-1].split(b"\x00"):
        head, name = entry.split(b"\t", 1)
        _mode, typ, _oid, length = head.split()
        if not name or not (typ == b"tree" and length == b"-" or
                            typ == b"blob" and length.isdigit()):
            raise ValueError("unexpected Git tree entry")
        n = 0 if typ == b"tree" else int(length)
        size += max(1, (n + block - 1) // block) * block
        nodes += 1
    return size, nodes


def check(phase, dest, checkout, revision, web, app):
    if phase not in ("stage", "copy", "cutover"):
        raise ValueError("unknown phase")
    fs = os.statvfs(dest)
    unit = fs.f_frsize
    if (unit <= 0 or fs.f_bsize <= 0 or fs.f_blocks <= 0 or fs.f_files <= 0 or
            not 0 <= fs.f_bavail <= fs.f_blocks or not 0 <= fs.f_favail <= fs.f_files):
        raise ValueError("unusable filesystem size or inode counters")
    block = max(unit, fs.f_bsize)
    estimates = []
    if phase == "stage":
        estimates += [estimate_source(checkout, revision, block), estimate_tree(web, block)]
    if phase in ("stage", "copy"):
        for name in LOCAL:
            item = app / name
            try:
                item.lstat()
            except FileNotFoundError:
                continue  # same optional copies as deploy.sh; other stat errors are fatal
            estimates.append(estimate_tree(item, block))
    # No reflink discounts. Fixed allowance for smoke/metadata; preserve recovery space at cutover.
    estimated = sum(x[0] for x in estimates)
    reserve = max(2 * GIB, (fs.f_blocks * unit + 19) // 20)
    required = reserve + 256 * MIB + (estimated * 5 + 3) // 4
    required_nodes = 4096 + (sum(x[1] for x in estimates) * 5 + 3) // 4
    # Repeat after scanning: other writers may have consumed space while measuring.
    fresh = os.statvfs(dest)
    if (fresh.f_frsize != unit or fresh.f_bsize != fs.f_bsize or fresh.f_blocks != fs.f_blocks
            or fresh.f_files != fs.f_files or not 0 <= fresh.f_bavail <= fresh.f_blocks
            or not 0 <= fresh.f_favail <= fresh.f_files):
        raise ValueError("filesystem counters changed or became unavailable")
    free = fresh.f_bavail * unit
    detail = (f"{phase}: {free // MIB} MiB available, {(required + MIB - 1) // MIB} MiB required; "
              f"inodes {fresh.f_favail} available, {required_nodes} required")
    if free < required or fresh.f_favail < required_nodes:
        raise ValueError("insufficient deployment space: " + detail)
    print("Deployment space OK: " + detail)
    return required


if __name__ == "__main__":
    try:
        phase, dest, checkout, revision, web, app = sys.argv[1:]
        check(phase, Path(dest), Path(checkout), revision, Path(web), Path(app))
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        sys.exit(f"Deployment disk check refused: {exc}")
