#!/usr/bin/env python3
"""Labelling of an SDRF against the sources that can contradict it.

usage: sdrf_label.py SDRF [--record pride.json] [--files files.json]
       prints a markdown section for the reviewer's checks

A study measured with TMT, iTRAQ or SILAC needs one row per file and channel and a labelling value
that names the reagent; writing `label free sample` for it collapses the design. Three sources can
contradict a label-free SDRF without reading the paper:
  modification  a TMT, iTRAQ or SILAC modification is listed in the SDRF itself;
  record        the PRIDE record's `quantificationMethods` or `identifiedPTMStrings` name the reagent;
  params        a deposited search-parameter file (MaxQuant mqpar.xml) sets isobaric labels or a
                SILAC multiplicity.
Free text of the record is not used: a method is often mentioned only to be contrasted. Dimethyl is
not treated as a label, since in a modification list it is nearly always the methylation PTM. A generic
label such as `isotope labeling` is labelled without naming a reagent and is never compared.
The script never fails.
"""
import csv
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

SENTINELS = {"not available", "not applicable"}
CLASSES = (
    ("tmt", re.compile(r"tmt|tandem mass tag", re.I)),
    ("itraq", re.compile(r"itraq", re.I)),
    ("silac", re.compile(r"silac|label:(?:13c|15n|2h)|\b(?:lys|arg)\s?(?:4|6|8|10)\b", re.I)),
)
NAMES = {"tmt": "TMT", "itraq": "iTRAQ", "silac": "SILAC"}
LIMIT = 10


def label_classes(text):
    return {name for name, rx in CLASSES if rx.search(text or "")}


def is_label_free(cell):
    v = (cell or "").strip().lower()
    return not v or "label free" in v or "label-free" in v or v in SENTINELS


def record_classes(record):
    """Labelling classes in the structured fields of a PRIDE record (a path or a dict)."""
    try:
        rec = json.loads(Path(record).read_text()) if not isinstance(record, dict) else record
        names = [str(q.get("name", "")) for q in rec.get("quantificationMethods") or []]
        names += [str(p.get("name", p)) if isinstance(p, dict) else str(p) for p in rec.get("identifiedPTMStrings") or []]
    except Exception:  # noqa: BLE001 - an unreadable record states nothing
        return set()
    return label_classes(" ".join(names))


def mqpar_classes(xml_bytes):
    """Labelling classes set in a MaxQuant mqpar.xml: isobaric labels, or SILAC labels/multiplicity above 1."""
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        return set()
    found = set()
    for group in root.iter("parameterGroup"):
        iso = [s.text for s in group.findall("./isobaricLabels/string") if s.text and s.text.strip()]
        if iso:
            found |= label_classes(" ".join(iso)) or {"tmt"}
        labels = [s.text for s in group.findall("./labels/string") if s.text and s.text.strip()]
        mult = (group.findtext("multiplicity") or "1").strip()
        if labels or (mult.isdigit() and int(mult) > 1):
            found.add("silac")
    return found


MAX_PARAM_BYTES = 3_000_000
MQPAR = re.compile(r"(^|/)mqpar\.xml$", re.I)


def fetch_url(url):
    import urllib.request  # noqa: PLC0415 - only the network path needs it

    with urllib.request.urlopen(url.replace("ftp://", "http://"), timeout=60) as r:
        return r.read(MAX_PARAM_BYTES + 1)


def params_classes(files_json, fetch=fetch_url, limit=2):
    """Labelling classes set in the deposit's MaxQuant parameter files, read from evidence/files.json `urls`.

    At most `limit` files, each under 3 MB; a file that cannot be read states nothing."""
    try:
        urls = json.loads(Path(files_json).read_text()).get("urls") or {}
    except Exception:  # noqa: BLE001
        return set()
    found = set()
    for name, url in [(k, v) for k, v in urls.items() if MQPAR.search(k)][:limit]:
        try:
            data = fetch(url)
        except Exception:  # noqa: BLE001
            continue
        if len(data) <= MAX_PARAM_BYTES:
            found |= mqpar_classes(data)
    return found


def _read(sdrf):
    with open(sdrf, newline="", encoding="utf-8-sig", errors="replace") as fh:
        rows = list(csv.reader(fh, delimiter="\t"))
    head = [h.strip().lower() for h in rows[0]] if rows else []
    return head, rows[1:]


def problems(sdrf, record=None, params=None):
    """[(source, text)] where source is modification, record or params, for a label-free SDRF."""
    head, rows = _read(sdrf)
    li = [i for i, h in enumerate(head) if h == "comment[label]"]
    if not li or not rows:
        return []
    cells = [r[i] for r in rows for i in li if i < len(r)]
    if not all(is_label_free(c) for c in cells):
        return []
    mi = [i for i, h in enumerate(head) if h == "comment[modification parameters]"]
    mods = label_classes(" ".join(r[i] for r in rows for i in mi if i < len(r)))
    out = []
    for kind, found, where in (("modification", mods, "the SDRF lists a"), ("record", record_classes(record) if record else set(), "the PRIDE record states"),
                               ("params", set(params or ()), "a deposited search-parameter file sets")):
        if found:
            out.append((kind, f"{where} {', '.join(NAMES[c] for c in sorted(found))} labelling"))
    return out


def section(sdrf, record=None, params=None):
    found = problems(sdrf, record, params)
    out = ["## Labelling (sdrf_label.py)", ""]
    if not found:
        out.append("The label column is consistent with the modifications, the record's quantification method and the search parameters that were read.")
        return "\n".join(out) + "\n"
    out += [
        "BLOCKER: every row says label free, but a source names a labelling reagent. A multiplexed study needs one row "
        "per channel of each file, with the reagent in comment[label]. Check the study's methods before "
        "deciding: rebuild the label and channel rows if the samples were labelled; keep label free only if the methods show "
        "the labelling was not applied to these runs, and say so with the evidence.",
        "",
    ]
    out += [f"- {kind}: {text}" for kind, text in found[:LIMIT]]
    return "\n".join(out) + "\n"


def main(argv):
    if not argv:
        print(__doc__, file=sys.stderr)
        return 0
    arg = lambda flag: argv[argv.index(flag) + 1] if flag in argv else None  # noqa: E731
    try:
        params = params_classes(arg("--files")) if arg("--files") else None
        print(section(Path(argv[0]), arg("--record"), params), end="")
    except Exception as e:  # noqa: BLE001 - a check that cannot run is a result, not a crash
        print(f"## Labelling\n\nThe check could not run ({type(e).__name__}: {e}).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
