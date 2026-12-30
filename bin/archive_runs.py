#!/usr/bin/env python3
"""List the run files inside the zip archives of a deposit, without downloading them.

usage: archive_runs.py EVIDENCE/files.json

Many deposits put all their runs in one zip (RAWFiles.zip). `sdrf-tools fetch` then lists only the zip, so the
annotate agent cannot see the runs and the coverage precheck calls every run in the SDRF "invented". This reads
the zip's central directory with HTTP range requests (a few kB to a few MB; ZIP64 included) and rewrites
files.json in place: `files` lists the runs inside each zip instead of the zip (Bruker .d and Waters .raw folders
as one run each), `deposited_files` keeps the original list and `archives` records each zip's url and run count,
or the error when it could not be read. Archives that fail are tried again in up to three later rounds (after 1, 3
and 5 minutes), since the PRIDE FTP server refuses bursts of requests. A deposit without zip files is left
untouched. The listing stops after TIME_BUDGET seconds; the archives not listed by then keep the zip. Exits 0 in
every case.
"""
import json
import struct
import sys
import time
import urllib.request
from pathlib import PurePosixPath

RUN_FILE = (".raw", ".wiff", ".wiff2", ".mzml", ".mzxml")
RUN_FOLDER = (".d", ".raw")
MAX_DIRECTORY = 200 * 1024 * 1024
WHOLE_FILE = 50 * 1024 * 1024  # a file up to this size is read whole when the server ignores the byte range


def zip_names(read, size):
    """Entry names of a zip, from its central directory. read(start, end) returns bytes start..end inclusive."""
    tail_start = max(0, size - 65557)
    tail = read(tail_start, size - 1)
    i = tail.rfind(b"PK\x05\x06")
    if i < 0:
        raise ValueError("no end of central directory record: not a zip")
    _, _, _, _, total, cd_size, cd_offset, _ = struct.unpack("<4sHHHHIIH", tail[i:i + 22])
    if total == 0xFFFF or cd_size == 0xFFFFFFFF or cd_offset == 0xFFFFFFFF:
        loc = tail[i - 20:i]
        if loc[:4] != b"PK\x06\x07":
            raise ValueError("ZIP64 locator missing")
        z64_offset = struct.unpack("<4sIQI", loc)[2]
        z64 = read(z64_offset, z64_offset + 55)
        if z64[:4] != b"PK\x06\x06":
            raise ValueError("ZIP64 end record missing")
        total, cd_size, cd_offset = struct.unpack("<4sQHHIIQQQQ", z64)[7:10]
    if cd_size > MAX_DIRECTORY:
        raise ValueError(f"central directory of {cd_size} bytes is too large")
    cd = read(cd_offset, cd_offset + cd_size - 1)
    names, p = [], 0
    while p + 46 <= len(cd) and cd[p:p + 4] == b"PK\x01\x02":
        flags = struct.unpack("<H", cd[p + 8:p + 10])[0]
        name_len, extra_len, comment_len = struct.unpack("<HHH", cd[p + 28:p + 34])
        raw = cd[p + 46:p + 46 + name_len]
        names.append(raw.decode("utf-8" if flags & 0x800 else "cp437", errors="replace"))
        p += 46 + name_len + extra_len + comment_len
    return names


def run_members(names):
    """The runs among zip entry names: run files, and .d/.raw folders as one run each, by base name."""
    runs = set()
    for name in names:
        parts = PurePosixPath(name).parts
        if not parts or "__MACOSX" in parts or parts[-1].startswith("._"):
            continue
        folder = next((p for p in parts[:-1] if p.lower().endswith(RUN_FOLDER)), None)
        if folder:
            runs.add(folder)
        elif not name.endswith("/") and parts[-1].lower().endswith(RUN_FILE):
            runs.add(parts[-1])
        elif name.endswith("/") and parts[-1].lower().endswith(RUN_FOLDER):
            runs.add(parts[-1])
    return sorted(runs)


def http_opener(url, tries=3):
    """(read, size) for a URL that serves byte ranges, in as few requests as possible (ftp.pride.ebi.ac.uk takes
    ~20 s per request): one suffix request gives the size and the last 64 kB, where the end records are; reads
    inside it are served from memory. Sequential, with a pause and retries on errors such as the 403 that
    ftp.pride.ebi.ac.uk gives under parallel reads. MassIVE's server ignores the range and sends the whole file,
    which can be many GB: then nothing of the body is read and ValueError is raised."""
    def call(req):
        for attempt in range(tries):
            try:
                with urllib.request.urlopen(req, timeout=120) as r:
                    if r.status != 206 and int(r.headers.get("Content-Length") or WHOLE_FILE + 1) > WHOLE_FILE:
                        raise ValueError("the server ignores byte ranges, so the zip is not listed")
                    return r.headers, r.read()
            except OSError:
                if attempt == tries - 1:
                    raise
                time.sleep(5 * (attempt + 1))

    headers, tail = call(urllib.request.Request(url, headers={"Range": "bytes=-65557"}))
    total = (headers.get("Content-Range") or "").rsplit("/", 1)[-1]
    size = int(total) if total.isdigit() else len(tail)
    tail_start = size - len(tail)

    def read(start, end):
        if start >= tail_start:
            return tail[start - tail_start:end - tail_start + 1]
        return call(urllib.request.Request(url, headers={"Range": f"bytes={start}-{end}"}))[1]
    return read, size


def _list(url, opener):
    """(entry count, runs) of the zip at url; raises on any failure."""
    if not url:
        raise ValueError("no url")
    read, size = opener(url)
    names = zip_names(read, size)
    return len(names), run_members(names)


def expand(files_json, opener=http_opener, waits=(), sleep=time.sleep, budget=None, clock=time.monotonic):
    """Rewrite files_json with the runs inside its zips. An archive that cannot be read is tried again in one more
    round per entry of `waits`, after sleeping that many seconds: ftp.pride.ebi.ac.uk refuses connections, or
    answers with a truncated tail, when a deposit has hundreds of zips, and these failures pass within minutes.
    The rounds stop as soon as every archive is listed. With `budget` (seconds by `clock`), no archive is started
    and no round is waited for once the budget is used: the archives not listed by then keep the zip itself."""
    with open(files_json) as fh:
        listing = json.load(fh)
    deposited = listing.get("files") or []
    zips = [f for f in deposited if f.lower().endswith(".zip")]
    if not zips:
        return listing
    urls = listing.get("urls") or {}
    listed, errors = {}, {}
    pending = list(zips)
    deadline = None if budget is None else clock() + budget
    over = f"not listed: the time budget of {budget} s was used up"
    for wait in (None, *waits):
        if wait is not None:
            if not pending or (deadline is not None and clock() + wait >= deadline):
                break
            sleep(wait)
        failed = []
        for name in pending:
            if deadline is not None and clock() >= deadline:
                errors.setdefault(name, over)
                failed.append(name)
                continue
            try:
                listed[name] = _list(urls.get(name), opener)
                errors.pop(name, None)
            except Exception as e:  # keep the zip itself; the agent can still look inside
                errors[name] = f"{type(e).__name__}: {e}"[:300]
                failed.append(name)
        pending = failed
    files, archives = [], {}
    for name in deposited:
        if name not in zips:
            files.append(name)
        elif name in listed:
            entries, runs = listed[name]
            archives[name] = {"url": urls[name], "entries": entries, "runs": len(runs)}
            files.extend(runs or [name])
        else:
            archives[name] = {"url": urls.get(name), "error": errors[name]}
            files.append(name)
    listing.update(files=files, deposited_files=deposited, archives=archives)
    with open(files_json, "w") as fh:
        json.dump(listing, fh, indent=1)
    return listing


# Waits (seconds) before the extra rounds over archives that could not be read, when run as a script.
RETRY_WAITS = (60, 180, 300)
# Time (seconds) for the whole listing when run as a script, well inside the 4 h of the prefill task: a deposit
# with hundreds of zips at ~20 s per request would otherwise use it all.
TIME_BUDGET = 3600


if __name__ == "__main__":
    try:
        out = expand(sys.argv[1], waits=RETRY_WAITS, budget=TIME_BUDGET)
        print(f"{sys.argv[1]}: {len(out.get('files') or [])} run files; archives: {out.get('archives', {})}")
    except Exception as e:
        print(f"archive listing skipped: {type(e).__name__}: {e}")
    sys.exit(0)
