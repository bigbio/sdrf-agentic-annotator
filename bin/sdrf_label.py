#!/usr/bin/env python3
"""The labelling section of the reviewer's checks.

usage: sdrf_label.py SDRF [--record pride.json] [--files files.json]
       prints a markdown section for the reviewer's checks

The rule is the label rule of sdrf-skills (tools.label_rules, also run by `sdrf-tools rules`): a label-free SDRF that
its modifications, a labelling characteristics column, the PRIDE record's structured fields or a deposited MaxQuant
mqpar.xml contradicts, and modification cells a search engine misreads (a reagent on the protein N-terminus only, a
reagent on residues with PP=Any N-term in one cell, a terminus in both TA= and PP= or written in TA=, a channel term
written as a modification, SILAC heavy or medium channels without a Label: modification). This script renders the
findings and names the pattern card that explains each one. The script never fails.
"""
import sys
from pathlib import Path

from tools.label_rules import (  # noqa: F401 - re-exported for the other bin/ scripts and the tests
    CHECK_IDS,
    DIMETHYL,
    LIMIT,
    MAX_PARAM_BYTES,
    NAMES,
    SENTINELS,
    is_label_free,
    label_classes,
    mqpar_classes,
    params_classes,
    position_findings,
    position_problems,
    problems,
    record_classes,
)


def card_note(check_id, cards):
    """' (pattern card: <id>)' when a pattern card explains this finding, else ''."""
    return f" (pattern card: {cards[check_id]})" if cards and check_id in cards else ""


def section(sdrf, record=None, params=None, cards=None):
    """The labelling section of the checks; `cards` maps check ids to pattern card ids (sdrf_patterns.check_map)."""
    found = problems(sdrf, record, params)
    misplaced = [text + card_note(cid, cards) for cid, text in position_findings(sdrf)]
    out = ["## Labelling (sdrf_label.py)", ""]
    if not found and not misplaced:
        out.append("The label column is consistent with the modifications, the record's quantification method and the search parameters that were read.")
        return "\n".join(out) + "\n"
    if misplaced:
        out += ["IMPORTANT: modification parameters the search would misread:", ""]
        out += [f"- {m}" for m in misplaced[:LIMIT]] + [""]
    if not found:
        return "\n".join(out)
    out += [
        "BLOCKER: every row says label free, but a source names a labelling reagent. A multiplexed study needs one row "
        "per channel of each file, with the reagent in comment[label]. Check the study's methods before "
        "deciding: rebuild the label and channel rows if the samples were labelled; keep label free only if the methods show "
        "the labelling was not applied to these runs, and say so with the evidence.",
        "",
    ]
    note = card_note("label.label-free-but-labelled", cards)
    out += [f"- {kind}: {text}{note}" for kind, text in found[:LIMIT]]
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
