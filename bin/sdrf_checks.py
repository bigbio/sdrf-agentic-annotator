#!/usr/bin/env python3
"""Run the reviewer's deterministic checks once, before the review agent starts.

usage: sdrf_checks.py SDRF OUT.md [--record pride.json] [--files files.json] [--cards PATTERN_CARDS_DIR]

The `sdrf-adversarial-review` skill asks the reviewer to hash the artifact and to run
`parse_sdrf validate-sdrf` for the active templates, `sdrf-tools check`, `score` and `structure`.
Each of those is a turn of the review model; run here they cost none. OUT.md holds the SHA-256 of
the content (CRLF and a lone CR folded to LF, as `sdrf-tools digest`) and every command with its exit
code and output. The script never fails: a command that cannot run is reported in OUT.md.
"""
import csv
import hashlib
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import sdrf_design
import sdrf_channel
import sdrf_channel_source
import sdrf_identity
import sdrf_label
import sdrf_patterns

TIMEOUT = 600


def content_digest(sdrf):
    """SHA-256 of the SDRF with CRLF and a lone CR folded to LF: the digest of `sdrf-tools digest`, which the review
    skill compares with artifact_sha256. The digest of the bytes would make an unchanged CRLF SDRF look changed."""
    return hashlib.sha256(Path(sdrf).read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")).hexdigest()


def active_templates(sdrf):
    """Template names in the `comment[sdrf template]` columns (NT=<name>;VV=<version>), in order."""
    with open(sdrf, newline="", encoding="utf-8-sig", errors="replace") as fh:
        rows = list(csv.reader(fh, delimiter="\t"))
    if not rows:
        return []
    cols = [i for i, h in enumerate(rows[0]) if h.strip().lower() == "comment[sdrf template]"]
    names = []
    for row in rows[1:]:
        for i in cols:
            if i < len(row):
                for part in row[i].split(";"):
                    part = part.strip()
                    if part.upper().startswith("NT=") and part[3:] and part[3:] not in names:
                        names.append(part[3:])
    return names


def commands(sdrf, record=None, files=None, rules=False):
    """(name, argv) of every check, in the order the skill lists them. Paths are absolute: the commands run in a scratch folder.

    `rules` adds `sdrf-tools rules` (the curation rules of sdrf-annotated-datasets, bigbio/sdrf-skills#263): only when
    the image's sdrf-tools has that command, which `report` asks first."""
    s = str(Path(sdrf).resolve())
    validate = ["parse_sdrf", "validate-sdrf", "-s", s]
    for t in active_templates(sdrf):
        validate += ["-t", t]
    validate.append("--use_ols_cache_only")
    cmds = [
        ("parse_sdrf validate-sdrf " + " ".join(validate[4:]), validate),
        ("sdrf-tools structure", ["sdrf-tools", "structure", s]),
        ("sdrf-tools check", ["sdrf-tools", "check", s]),
        ("sdrf-tools score", ["sdrf-tools", "score", s]),
        ("parse_sdrf convert-openms -t2", ["parse_sdrf", "convert-openms", "-s", s, "-t2"]),
    ]
    if record:
        cmds.append(("sdrf-tools reconcile", ["sdrf-tools", "reconcile", s, "--record", str(Path(record).resolve())]))
    if rules:
        # --offline only when the fetch failed (no record, no file list): it also stops --files being read
        argv = ["sdrf-tools", "rules", s] + ([] if record or files else ["--offline"])
        if record:
            argv += ["--record", str(Path(record).resolve())]
        if files:
            argv += ["--files", str(Path(files).resolve())]
        cmds.append(("sdrf-tools rules", argv))
    return cmds


BLOCKER_LINE = re.compile(r"^- \*\*BLOCKER\*\*", re.M)  # how `sdrf-tools rules` renders a blocker finding


def probe_rules(run=None):
    """("available" | "absent" | "unknown", why) for the `rules` command of the sdrf-tools on PATH.

    "absent" only when argparse rejects the subcommand (images built before bigbio/sdrf-skills#263): the one case in
    which the reviewer may check the rules by hand. Any other probe failure is "unknown", which reads as incomplete."""
    try:
        code, text = (run or run_command)(["sdrf-tools", "rules", "--help"])
    except Exception as e:  # noqa: BLE001 - sdrf-tools missing or the probe timed out: not proof that rules is absent
        return "unknown", f"{type(e).__name__}: {e}"
    text = text or ""
    first = text.strip().splitlines()[-1:] or [""]
    why = f"probe exit {code}: {first[0][:200]}"
    if code == 0:
        return "available", why
    return ("absent" if "invalid choice" in text else "unknown"), why


def rules_state(code, text):
    """One line the reviewer can rely on whatever the output cap cuts: COMPLETED or INCOMPLETE, and the blockers."""
    blockers = BLOCKER_LINE.findall(text or "")
    if code == 0:
        return "Rules result: COMPLETED, no blocker."
    if code == 1 and blockers:
        return f"Rules result: COMPLETED, {len(blockers)} BLOCKER finding(s) (listed first in the output)."
    return ("Rules result: INCOMPLETE (the check did not finish: non-zero exit without a blocker finding, or it "
            "could not run). This is not a pass; do not waive it.")


def run_command(cmd):
    """Exit code and combined output; convert-openms writes files, so every command runs in a scratch folder."""
    with tempfile.TemporaryDirectory() as tmp:
        p = subprocess.run(cmd, cwd=tmp, capture_output=True, text=True, timeout=TIMEOUT)
    return p.returncode, (p.stdout + p.stderr).strip()


def report(sdrf, record=None, run=run_command, limit=6000, files=None, cards_dir=None, manifest=None):
    sdrf = Path(sdrf)
    out = [
        f"# Deterministic checks of {sdrf.name}",
        "",
        "Run by the pipeline on this exact file before the review. Use these results; do not run these commands again.",
        "",
        f"SHA-256 (of the content, as `sdrf-tools digest`): {content_digest(sdrf)}",
        f"Active templates (from comment[sdrf template]): {', '.join(active_templates(sdrf)) or 'none declared'}",
        "",
    ]
    probe, why = probe_rules(run)
    for name, cmd in commands(sdrf, record, files, probe == "available"):
        try:
            code, text = run(cmd)
        except Exception as e:  # noqa: BLE001 - a check that cannot run is a result, not a crash
            code, text = "not run", f"{type(e).__name__}: {e}"
        state = rules_state(code, text) if name == "sdrf-tools rules" else None
        cap = limit * 4 if state else limit  # rules findings are what the reviewer must see
        if len(text) > cap:
            text = text[:cap] + f"\n[cut: {len(text) - cap} more characters]"
        out += [f"## {name} (exit {code})", ""] + ([state, ""] if state else []) + ["```", text, "```", ""]
    if probe == "absent":
        out += ["## sdrf-tools rules (not available)", "", f"`sdrf-tools rules` is not available here ({why}); images "
                "built before bigbio/sdrf-skills#263 lack it. The corpus rules were not run: the labelling section below "
                "covers the label rule, and the organism part rule has to be checked by hand.", ""]
    elif probe == "unknown":
        out += ["## sdrf-tools rules (exit not run)", "", "Rules result: INCOMPLETE (the availability probe failed: "
                f"{why}). This is not a pass; do not waive it.", ""]
    out.append(sdrf_identity.section(sdrf))
    try:
        cards = sdrf_patterns.check_map(sdrf_patterns.load_cards(cards_dir)[0]) if cards_dir else None
    except Exception:  # noqa: BLE001 - a malformed card costs the card names, not the checks
        cards = None
    kw = {"cards": cards} if cards else {}  # findings name the pattern card that explains them
    out.append(sdrf_label.section(sdrf, record, sdrf_label.params_classes(files) if files else None, **kw))
    out.append(sdrf_channel.section(sdrf, **kw))
    if manifest:
        out.append(sdrf_channel_source.section(sdrf, manifest))
    out.append(sdrf_design.section(sdrf, **kw))
    return "\n".join(out)


def main(argv):
    if len(argv) < 2:
        print(__doc__, file=sys.stderr)
        return 0
    sdrf, out = argv[0], argv[1]
    record = argv[argv.index("--record") + 1] if "--record" in argv else None
    if record and not Path(record).is_file():
        record = None
    files = argv[argv.index("--files") + 1] if "--files" in argv else None
    cards_dir = argv[argv.index("--cards") + 1] if "--cards" in argv else None
    if cards_dir and not Path(cards_dir).is_dir():
        cards_dir = None
    manifest = argv[argv.index("--manifest") + 1] if "--manifest" in argv else None
    if manifest and not Path(manifest).is_file():
        manifest = None
    try:
        text = report(sdrf, record, files=files, cards_dir=cards_dir, manifest=manifest)
    except Exception as e:  # noqa: BLE001
        text = f"# Deterministic checks\n\nThe checks could not run ({type(e).__name__}: {e}). Run them yourself.\n"
    Path(out).write_text(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
