#!/usr/bin/env python3
"""Labelling named by the result files a submitter deposited.

usage: sdrf_results.py FILE [FILE ...]     prints the labelling found in the head of each file

A study's result tables carry its labelling more reliably than the record text: a TMT experiment has
`Reporter intensity N` columns, a SILAC one `Intensity L` and `Intensity H`, an mzTab file lists the
quantification reagent of every assay. Only the head of a file is read (the header row, the first
thousand evidence rows, the metadata block), so a few hundred kilobytes fetched with an HTTP Range
request are enough. Every reader returns {class: size}, with class one of tmt, itraq, silac and size
the number of channels (reporter columns, labels, assays), or {} when the file shows no labelling.
A header-recognised table is found under any file name by the caller's choice of names.
Not read here: Proteome Discoverer .msf/.pdResult (SQLite), and tables inside ZIP archives.
"""
import csv
import io
import re
import sys
import urllib.request
import zlib

import sdrf_label

HEAD_BYTES = 262144
REPORTER = re.compile(r"^reporter intensity (?:corrected )?(\d+)$", re.I)
HEAVY = re.compile(r"^intensity ([lmh])$", re.I)


def table_labels(columns):
    """Labelling implied by the column names of a MaxQuant proteinGroups or evidence table."""
    numbers = {int(m.group(1)) for c in columns for m in [REPORTER.match(c.strip())] if m}
    marks = {m.group(1).lower() for c in columns for m in [HEAVY.match(c.strip())] if m}
    if numbers:
        # MaxQuant labels the reporters of TMT 2..18-plex and iTRAQ 4- and 8-plex alike
        return {("itraq" if len(numbers) in (4, 8) else "tmt"): len(numbers)}
    if len(marks) >= 2:
        return {"silac": len(marks)}
    return {}


def evidence_labels(text):
    rows = csv.reader(io.StringIO(text), delimiter="\t")
    head = next(rows, [])
    low = [c.strip().lower() for c in head]
    if "labeling state" not in low:
        return {}
    i = low.index("labeling state")
    states = {r[i].strip() for r in rows if len(r) > i and r[i].strip()}
    return {"silac": len(states)} if any(s not in ("0", "") for s in states) else {}


def mztab_labels(text):
    found = {}
    for line in text.splitlines():
        if not line.startswith("MTD") or "quantification_reagent" not in line:
            continue
        for cls in sdrf_label.label_classes(line.split("\t", 2)[-1]):
            found[cls] = found.get(cls, 0) + 1
    return found


def workflow_labels(text):
    if not re.search(r"run-tmtintegrator\s*=\s*true", text, re.I):
        return {}
    m = re.search(r"channel_num\s*=\s*\D*(\d+)", text, re.I)
    return {"tmt": int(m.group(1)) if m else 0}


def head_text(name, data):
    if name.lower().endswith(".gz"):
        try:
            data = zlib.decompressobj(31).decompress(data)
        except zlib.error:
            return ""
    return data.decode("utf-8", "replace")


def labels_of(name, data):
    """Labelling in the head of one result file, or None when the file is not one this reads."""
    low = name.lower().removesuffix(".gz")
    if low.endswith("proteingroups.txt"):
        return table_labels(head_text(name, data).split("\n", 1)[0].rstrip("\r").split("\t"))
    if low.endswith("evidence.txt"):
        text = head_text(name, data)
        out = table_labels(text.split("\n", 1)[0].rstrip("\r").split("\t"))
        return out or evidence_labels(text)
    if "mztab" in low:
        return mztab_labels(head_text(name, data))
    if low.endswith("fragpipe.workflow"):
        return workflow_labels(head_text(name, data))
    return None


def fetch_head(url, n=HEAD_BYTES, timeout=60):
    req = urllib.request.Request(url, headers={"Range": f"bytes=0-{n - 1}"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(n)


def main(argv):
    if not argv:
        print(__doc__, file=sys.stderr)
        return 0
    for a in argv:
        try:
            data = fetch_head(a) if a.startswith("http") else open(a, "rb").read(HEAD_BYTES)
            print(a, labels_of(a.rsplit("/", 1)[-1], data))
        except Exception as e:  # noqa: BLE001
            print(a, f"unreadable: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
