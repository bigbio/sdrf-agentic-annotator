#!/usr/bin/env python3
"""Experimental design of an SDRF against what its own file names reveal.

usage: sdrf_design.py SDRF
       prints a markdown section for the reviewer's checks

A reviewer who reads the finished table sees columns that look filled in. What it cannot see is a
variable the table leaves out. Four patterns that repeatedly cost a review round are detected here
without reading the paper:
  cue       a word in the data-file names splits the runs into groups (input and eluate, treated and
            untreated), yet no cell and no column of the table says the same thing;
  id_factor a factor that is a sample identifier: its values repeat the source names, or the factor is
            named for the sample and has a different value on every row. A factor names the
            compared variable and is shared by the runs of one group;
  uniform   four or more runs with identical characteristics and no factor value: either the
            study has no contrast, or the table does not carry it;
  hollow    a factor that is `not available` or `not applicable` on every row: it names a variable
            but compares nothing, and it does not count as a factor for the uniform check;
  sentinels one column mixing `not available` and `not applicable`.
Only cue, id_factor, hollow and uniform stop a review: each needs the study's methods to be settled, either
by adding the variable or by stating why the study has none. Sentinels are a note.
The script never fails.
"""
import csv
import re
import sys
from pathlib import Path

SENTINELS = {"not available", "not applicable"}
FILE_COL = "comment[data file]"
SKIP = {FILE_COL, "comment[file uri]", "source name", "assay name"}
SAMPLE_FACTOR = re.compile(r"^factor value\[\s*(sample(\s+(name|id|identifier|number|label))?|id|name|run|replicate)\s*\]$")
MIN_RUNS = 4
MIN_CUE = 3
LIMIT = 8


def check_id(kind):
    """The stable id of a finding kind, as pattern cards name it: design.<kind, hyphenated>."""
    return "design." + kind.replace("_", "-").replace(" ", "-")


def card_note(kind, cards):
    """' (pattern card: <id>)' when a pattern card explains this kind of finding, else ''."""
    cid = check_id(kind)
    return f" (pattern card: {cards[cid]})" if cards and cid in cards else ""


CHECK_IDS = frozenset(check_id(k) for k in ("cue", "id_factor", "hollow", "sentinels", "uniform"))


def read(sdrf):
    with open(sdrf, newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f, delimiter="\t"))
    if not rows:
        return [], []
    head = [h.strip() for h in rows[0]]
    return head, [r + [""] * (len(head) - len(r)) for r in rows[1:] if any(c.strip() for c in r)]


def words(name):
    stem = re.sub(r"\.[A-Za-z0-9]{1,6}$", "", name)
    stem = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", stem)
    return [w for w in re.findall(r"[a-z]+", stem.lower()) if len(w) >= MIN_CUE]


def cues(files):
    """Substrings of the file names that occur in some, not all, of the files, longest first."""
    where = {}
    for i, name in enumerate(files):
        for w in words(name):
            for a in range(len(w)):
                for b in range(a + MIN_CUE, len(w) + 1):
                    where.setdefault(w[a:b], set()).add(i)
    groups = {}
    for s, idx in where.items():
        if 2 <= len(idx) < len(files):
            groups.setdefault(frozenset(idx), []).append(s)
    out = []
    for idx, subs in groups.items():
        for s in subs:
            if not any(s != t and s in t for t in subs):
                out.append((s, idx))
    return sorted(out, key=lambda x: (min(x[1]), x[0]))


def encoded(cue, idx, head, rows):
    n = len(rows)
    keep = [j for j, h in enumerate(head) if h.lower() not in SKIP]
    if any(cue in rows[i][j].lower() for i in range(n) for j in keep):
        return True
    for j in keep:
        by = {}
        for i in range(n):
            by.setdefault(rows[i][j].strip().lower(), set()).add(i)
        for g in by.values():
            if idx <= g < set(range(n)) or g == set(range(n)) - idx:
                return True
    return False


def problems(sdrf):
    try:
        head, rows = read(sdrf)
    except Exception:  # noqa: BLE001 - a check that cannot run is a result, not a crash
        return []
    low = [h.lower() for h in head]
    if FILE_COL not in low or len(rows) < 2:
        return []
    out = []
    files = [r[low.index(FILE_COL)] for r in rows]
    if len(rows) >= MIN_RUNS:
        open_cues = []
        for cue, idx in cues(files):
            if not encoded(cue, idx, head, rows) and cue not in open_cues:
                open_cues.append(cue)
        if open_cues:
            out.append(("cue", "file names carry " + ", ".join(open_cues[:LIMIT])
                        + " but no cell or column of the table says it (words that split the runs into groups)"))
    for j, h in enumerate(low):
        vals = [r[j].strip() for r in rows]
        if h.startswith("factor value[") and len(rows) >= MIN_RUNS and len(set(vals)) == len(vals):
            names = [r[low.index("source name")].strip().lower() for r in rows] if "source name" in low else []
            if [v.lower() for v in vals] == names or SAMPLE_FACTOR.match(h):
                out.append(("id_factor", f"{head[j]} has a different value on every row ({vals[0]}, {vals[1]}, ...): "
                            "a factor is shared by the runs of one group, a sample identifier is not a factor"))
        if h.startswith("factor value[") and {v.lower() for v in vals} <= SENTINELS:
            out.append(("hollow", f"{head[j]} is not available or not applicable on every row: a factor carries the compared groups; "
                        "take the groups from the study, or remove the factor if the study has no such contrast"))
        used = {v.lower() for v in vals} & SENTINELS
        if len(used) > 1 and h not in SKIP:
            out.append(("sentinels", f"{head[j]} mixes not available and not applicable"))
    has_factor = any(h.startswith("factor value[") and {r[j].strip().lower() for r in rows} - SENTINELS
                     for j, h in enumerate(low))
    chars = [j for j, h in enumerate(low) if h.startswith("characteristics[")]
    if len(rows) >= MIN_RUNS and not has_factor and chars and len({tuple(r[j] for j in chars) for r in rows}) == 1:
        out.append(("uniform", f"{len(rows)} runs have identical characteristics and no factor value"))
    return out


def section(sdrf, cards=None):
    """The design section of the checks; `cards` maps check ids to pattern card ids (sdrf_patterns.check_map)."""
    found = problems(sdrf)
    out = ["## Experimental design (sdrf_design.py)", ""]
    if not found:
        return "\n".join(out + ["No design problems found: the file names, factors and sentinels are consistent with the table.\n"])
    stops = [f for f in found if f[0] != "sentinels"]
    if stops:
        out += [
            "BLOCKER: the table may leave out a compared variable. Read the study's methods and figure legends for the "
            "variables the runs differ in (genotype, treatment, time, enrichment or control, cross-linking, fraction), "
            "take each run's assignment from the deposited metadata, and encode it as a characteristic and a factor value. "
            "Keep the table as it is only if the study has no such contrast, and say so with the evidence. A run whose "
            "assignment cannot be recovered is `not available`, never the first sample's value.",
            "",
        ]
    out += [f"- {kind}: {text}{card_note(kind, cards)}" for kind, text in found]
    return "\n".join(out) + "\n"


def main(argv):
    if not argv:
        print(__doc__, file=sys.stderr)
        return 0
    try:
        print(section(Path(argv[0])), end="")
    except Exception as e:  # noqa: BLE001
        print(f"## Experimental design (sdrf_design.py)\n\nThe check could not run: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
