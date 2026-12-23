#!/usr/bin/env python3
"""The organism-part section of the reviewer's checks.

usage: sdrf_organism_part.py SDRF
       prints a markdown section for the reviewer's checks

The rule is the corpus rule of sdrf-skills (tools.organism_part, run by `sdrf-tools rules`): an organism part is never
`not available` or a placeholder such as `cell culture` or the cell line's own name; `not applicable` only where the
organism has no anatomical part (bacteria, archaea, viruses, single-celled eukaryotes) or the sample is synthetic;
`multicellular organism` (or `whole plant`) for a whole organism. For a cell line, the cell-line database gives the
tissue of origin. The SDRF specification still allows `not available`: the rule is stricter than the specification.
An image whose sdrf-skills predates the rule reports the section as not run. The script never fails.
"""
import sys
from pathlib import Path

LIMIT = 12
HEADER = "## Organism part (sdrf-tools rules)"
_DEFAULT = object()


def _rule():
    """tools.organism_part.check_organism_part from the pinned sdrf-skills, or None when it predates the rule."""
    try:
        from tools.organism_part import check_organism_part
    except ImportError:
        return None
    return check_organism_part


def _taxonomy():
    from tools.organism_part import default_taxonomy
    return default_taxonomy()


def _celllines():
    from tools.cellline_db import CellLineDatabase
    db = CellLineDatabase()
    db.load()
    return db


def _rows(rows):
    shown = ", ".join(str(r) for r in rows[:LIMIT])
    return shown + (f" (+{len(rows) - LIMIT} more)" if len(rows) > LIMIT else "")


def section(sdrf, taxonomy=_DEFAULT, celllines=_DEFAULT):
    rule = _rule()
    out = [HEADER, ""]
    if rule is None:
        out.append("Not run: the image's sdrf-skills predates the organism-part rule. Check characteristics[organism part] "
                   "yourself: never `not available`, `cell culture` or the cell line's name.")
        return "\n".join(out) + "\n"
    try:
        findings = rule(str(sdrf), taxonomy=_taxonomy() if taxonomy is _DEFAULT else taxonomy,
                        celllines=_celllines() if celllines is _DEFAULT else celllines)
    except Exception as e:  # noqa: BLE001 - a check that cannot run is a result, not a crash
        out.append(f"The check could not run ({type(e).__name__}: {e}).")
        return "\n".join(out) + "\n"
    if not findings:
        out.append("characteristics[organism part] follows the corpus rule.")
        return "\n".join(out) + "\n"
    if any(f.level == "blocker" for f in findings):
        out += ["BLOCKER: an organism part that is not a tissue, fluid or whole organism. Find it in the paper, the "
                "record or the supplement (for a cell line, its tissue of origin). If no source gives it, the SDRF goes "
                "to manual curation: never guess a tissue.", ""]
    for f in sorted(findings, key=lambda f: f.level != "blocker"):
        hint = f" Suggested: `{f.suggestion}`." if f.suggestion else ""
        out.append(f"- **{f.level.upper()}** (rows {_rows(f.rows)}): {f.message}{hint}")
    return "\n".join(out) + "\n"


def main(argv):
    if not argv:
        print(__doc__, file=sys.stderr)
        return 0
    print(section(Path(argv[0])), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
