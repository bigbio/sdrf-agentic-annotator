#!/usr/bin/env python3
"""Check that the channel in comment[label] fits the data file and the study.

usage: sdrf_channel.py SDRF

Two deterministic findings for multiplexed studies (SILAC, TMT, iTRAQ):
- file name: a file that has one row and whose name says light, medium or heavy, but whose label names another channel.
- one channel: every labelled row carries the same channel of a reagent that has several (a heavy-only SILAC study,
  a single TMT channel), which means the other channels were not written out.
"""
import csv
import re
import sys
from collections import defaultdict
from pathlib import Path

LIMIT = 8
WORD = re.compile(r"(?<![a-z])(light|medium|heavy)(?![a-z])")
KINDS = (("SILAC", re.compile(r"silac", re.I)), ("TMT", re.compile(r"tmt", re.I)), ("iTRAQ", re.compile(r"itraq", re.I)))


def _read(sdrf):
    with open(sdrf, newline="", encoding="utf-8-sig", errors="replace") as fh:
        rows = list(csv.reader(fh, delimiter="\t"))
    head = [h.strip().lower() for h in rows[0]] if rows else []
    return head, rows[1:]


def _name(cell):
    for part in cell.split(";"):
        if part.strip().upper().startswith("NT="):
            return part.strip()[3:]
    return cell.strip()


def problems(sdrf):
    """[(kind, text)] with kind 'file name' or 'one channel'."""
    head, rows = _read(sdrf)
    li = [i for i, h in enumerate(head) if h == "comment[label]"]
    fi = [i for i, h in enumerate(head) if h == "comment[data file]"]
    if not li or not fi:
        return []
    pairs = [(_name(r[li[0]]), r[fi[0]].strip()) for r in rows if len(r) > max(li[0], fi[0])]
    out = []
    per_file = defaultdict(list)
    for label, f in pairs:
        per_file[f].append(label)
    bad = []
    for f, labels in per_file.items():
        if len(labels) != 1 or "silac" not in labels[0].lower():
            continue
        said = set(WORD.findall(Path(f).stem.lower()))
        have = labels[0].lower().rsplit(" ", 1)[-1]
        if len(said) == 1 and have not in said:
            bad.append(f"{f} is labelled {labels[0]}")
    if bad:
        out.append(("file name", f"{len(bad)} file(s) whose name names another channel than the label: " + "; ".join(bad[:LIMIT])))
    for kind, rx in KINDS:
        labels = {label for label, _ in pairs if rx.search(label)}
        if len(labels) == 1:
            out.append(("one channel", f"every {kind} row carries the same channel, {next(iter(labels))}"))
    return out


def section(sdrf):
    found = problems(sdrf)
    out = ["## Channels (sdrf_channel.py)", ""]
    if not found:
        out.append("No label channel contradicts a data file name, and no multiplexed study is written out with a single channel.")
        return "\n".join(out) + "\n"
    out += [
        "BLOCKER: the label channels do not fit the files. Check the paper or the results files for which channel each "
        "file and each sample carries. A multiplexed file needs one row per channel; a single-channel file is correct "
        "only if the methods say the other channels were not used.",
        "",
    ]
    out += [f"- {kind}: {text}" for kind, text in found]
    return "\n".join(out) + "\n"


def main(argv):
    if not argv:
        print(__doc__, file=sys.stderr)
        return 0
    try:
        print(section(Path(argv[0])), end="")
    except Exception as e:  # noqa: BLE001 - a check that cannot run is a result, not a crash
        print(f"## Channels\n\nThe check could not run ({type(e).__name__}: {e}).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
