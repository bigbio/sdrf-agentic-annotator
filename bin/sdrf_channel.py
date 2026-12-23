#!/usr/bin/env python3
"""Check that the channel in comment[label] fits the data file and the study.

usage: sdrf_channel.py SDRF

Deterministic findings for multiplexed studies (SILAC, TMT, iTRAQ):
- file name: a file that has one row and whose name says light, medium or heavy, but whose label names another channel.
- same sample: the channels of a SILAC file have different source names but no characteristic or factor tells them
  apart, so they look like one culture split into two samples (pulsed SILAC, or a design the file does not state).
- shared assay name: channels of one file that share both source name and assay name. A pulse design keeps one
  source name per file, but each channel needs its own assay name (`<run>-light`, `<run>-heavy`); parse_sdrf rejects
  a repeated source name + assay name pair.
- duplicate modification: a row that carries the same modification in two columns.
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


def check_id(kind):
    """The stable id of a finding kind, as pattern cards name it: channel.<kind, hyphenated>."""
    return "channel." + kind.replace("_", "-").replace(" ", "-")


def card_note(kind, cards):
    """' (pattern card: <id>)' when a pattern card explains this kind of finding, else ''."""
    cid = check_id(kind)
    return f" (pattern card: {cards[cid]})" if cards and cid in cards else ""


CHECK_IDS = frozenset(check_id(k) for k in ("file name", "one channel", "same sample", "duplicate modification"))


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


def _same_sample(head, rows, label_col, file_col):
    src = head.index("source name") if "source name" in head else None
    desc = [i for i, h in enumerate(head) if h.startswith(("characteristics[", "factor value["))]
    if src is None or not desc:
        return []
    by_file = defaultdict(list)
    for r in rows:
        if len(r) > max(label_col, file_col, src, *desc, 0) and "silac" in r[label_col].lower():
            by_file[r[file_col].strip()].append(r)
    split = [f for f, rs in by_file.items()
             if len({r[label_col] for r in rs}) > 1 and len({r[src] for r in rs}) == len(rs)
             and len({tuple(r[i] for i in desc) for r in rs}) == 1]
    if not split:
        return []
    return [("same sample", f"{len(split)} SILAC file(s) whose channels have different source names but identical "
             "characteristics, e.g. " + "; ".join(split[:LIMIT]) + ". A pulse design (one culture, light then heavy) "
             "has one source name per file and gives each channel its own assay name; a mix of different samples needs a "
             "characteristic that differs")]


def _shared_assay(head, rows, label_col):
    if "source name" not in head or "assay name" not in head:
        return []
    src, assay = head.index("source name"), head.index("assay name")
    labels = defaultdict(set)
    for r in rows:
        if len(r) > max(src, assay, label_col):
            labels[(r[src].strip(), r[assay].strip())].add(_name(r[label_col]))
    shared = [a for (_, a), ls in labels.items() if len(ls) > 1]
    if not shared:
        return []
    return [("shared assay name", f"{len(shared)} assay name(s) carry several channels under one source name, e.g. "
             + "; ".join(shared[:LIMIT]) + f". Give each channel its own assay name ({shared[0]}-light, "
             f"{shared[0]}-heavy); a pulse design keeps the shared source name")]


def _duplicate_modification(head, rows):
    cols = [i for i, h in enumerate(head) if h == "comment[modification parameters]"]
    bad = sum(1 for r in rows if len({r[i].strip() for i in cols if i < len(r) and r[i].strip()}) < len([i for i in cols if i < len(r) and r[i].strip()]))
    return [("duplicate modification", f"{bad} row(s) carry the same modification in two columns")] if bad else []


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
    out += (_same_sample(head, rows, li[0], fi[0]) + _shared_assay(head, rows, li[0])
            + _duplicate_modification(head, rows))
    for kind, rx in KINDS:
        labels = {label for label, _ in pairs if rx.search(label)}
        if len(labels) == 1:
            out.append(("one channel", f"every {kind} row carries the same channel, {next(iter(labels))}"))
    return out


def section(sdrf, cards=None):
    """The channel section of the checks; `cards` maps check ids to pattern card ids (sdrf_patterns.check_map)."""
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
    if all(k == "same sample" for k, _ in found):
        out[2] = ("CHECK: the channels of these files are written as separate samples that nothing tells apart. Read the "
                  "methods: a pulse design shares one source name per file and gives each channel its own assay "
                  "name, a mix of different samples needs a characteristic that differs.")
    out += [f"- {kind}: {text}{card_note(kind, cards)}" for kind, text in found]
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
