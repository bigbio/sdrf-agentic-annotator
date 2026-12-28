#!/usr/bin/env python3
"""Check that the channel-to-sample map of a multiplexed SDRF is stated by a source, not inferred.

usage: sdrf_channel_source.py SDRF MANIFEST

For a multiplexed SDRF (two or more label channels), reads the evidence manifest (claims, limitations and
uncertainties) and reports every sentence that ties the channel map to an inference: "inferred from the
reporter-ion intensities", "not confirmed by any source", "not stated", the order of channels or files, and an
uncertainty recorded on the label column. A channel map that a source does not state is a guess (sdrf-skills,
sdrf-annotate references/channel-map.md), so the review treats this section's BLOCKER as a failing finding.
The check reads only what the manifest admits; the review prompt also asks the reviewer to trace the map itself.
"""
import csv
import json
import re
import sys
from pathlib import Path

LIMIT = 6
LABEL_FREE = re.compile(r"label[ _-]?free", re.I)
# a sentence about the channel map: a channel, reporter, TMT, iTRAQ or plex word ("label" is too general)
CHANNEL = re.compile(r"\b(?!complex)(channels?|reporter|tmt\w*|itraq\w*|\w*plex\w*|isobaric)\b", re.I)
# an admission that the map is not stated by a source
INFER = re.compile(
    r"(?<!\bnot )(?<!\bnever )(?<!\bwithout )(?<!instead of a )(?<!instead of )\b("
    r"inferred|infer(?:red|ring)? from|deduced|guess(?:ed)?|assumed|assumption|reconstructed from|"
    r"not confirmed|unconfirmed|not stated|not published|not given|not reported|not documented|"
    r"no source(?! name)|not in any source|stated by no source|unknown|"
    r"(?:from|by|on) (?:the )?reporter[- ]ion (?:intensit|ratio)\w*|fold[- ]change direction"
    r")",
    re.I,
)
SENTENCE = re.compile(r"(?<!\be\.g\.)(?<!\bi\.e\.)(?<=[.!?])\s+")


def multiplexed(sdrf):
    """True when the SDRF has two or more label channels other than label free."""
    with open(sdrf, newline="", encoding="utf-8-sig", errors="replace") as fh:
        rows = list(csv.reader(fh, delimiter="\t"))
    if not rows:
        return False
    head = [c.strip().lower() for c in rows[0]]
    cols = [i for i, c in enumerate(head) if c == "comment[label]"]
    labels = {r[i].strip() for r in rows[1:] for i in cols if i < len(r) and r[i].strip()}
    return len({v for v in labels if not LABEL_FREE.search(v)}) >= 2


def texts(manifest):
    """(where, text) pairs from the manifest's claims, limitations and uncertainties."""
    m = json.loads(Path(manifest).read_text())
    out = []

    def items(v):  # a list, or one string or object written in its place
        return v if isinstance(v, list) else [v] if v else []

    for c in items(m.get("claims")):
        if isinstance(c, dict):
            where = f"claim {c.get('id', '?')}"
            out += [(where, str(c.get(k))) for k in ("evidence", "value") if c.get(k)]
    for i, x in enumerate(items(m.get("limitations"))):
        out.append((f"limitation {i + 1}", x if isinstance(x, str) else json.dumps(x)))
    for i, u in enumerate(items(m.get("uncertainties"))):
        if isinstance(u, dict):
            col = str(u.get("column") or "")
            reason = str(u.get("reason") or "")
            # an open question on the label column is itself an unconfirmed channel map
            text = reason if CHANNEL.search(reason) or "label" not in col.lower() else f"channel map unknown; {reason}"
            out.append((f"uncertainty {i + 1} ({col})", text))
        else:
            out.append((f"uncertainty {i + 1}", str(u)))
    return out


def findings(sdrf, manifest):
    """(where, sentence) for each manifest sentence that says the channel map is inferred or unconfirmed."""
    if not multiplexed(sdrf):
        return []
    found = []
    for where, text in texts(manifest):
        for s in SENTENCE.split(text):
            if CHANNEL.search(s) and INFER.search(s):
                found.append((where, s.strip()))
    return found


def section(sdrf, manifest):
    """The channel map source section of the checks."""
    out = ["## Channel map source (sdrf_channel_source.py)", ""]
    try:
        found = findings(sdrf, manifest)
    except Exception as e:  # noqa: BLE001 - a check that cannot run is a result, not a crash
        out.append(f"The check could not read the evidence manifest ({type(e).__name__}: {e}). Trace the channel map "
                   "to its source by hand.")
        return "\n".join(out) + "\n"
    if not found:
        out.append("No sentence of the evidence manifest says the channel-to-sample map is inferred or unconfirmed "
                   "(or the study is not multiplexed). Still trace each channel's sample to the source that states it.")
        return "\n".join(out) + "\n"
    out += [
        "BLOCKER: the evidence manifest says the channel-to-sample map is not stated by a source. A map inferred from "
        "reporter intensities, fold-change direction, the order of channels or files, or from what fits the design "
        "is a guess. Fail the SDRF unless you find the source that states the map, and say it needs manual curation.",
        "",
    ]
    out += [f"- {where}: \"{s[:240]}\"" for where, s in found[:LIMIT]]
    if len(found) > LIMIT:
        out.append(f"- and {len(found) - LIMIT} more")
    return "\n".join(out) + "\n"


def main(argv):
    if len(argv) < 2:
        print(__doc__, file=sys.stderr)
        return 0
    print(section(Path(argv[0]), Path(argv[1])), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
