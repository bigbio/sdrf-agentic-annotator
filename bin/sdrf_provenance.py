#!/usr/bin/env python3
"""Write the provenance record of an SDRF (<PXD>.provenance.json) with `sdrf-tools provenance append`.

usage:
  sdrf_provenance.py review PXD --step STEP --sdrf SDRF --manifest MANIFEST --review REPORT
                     [--record RECORD] [--previous SDRF] [--baseline SDRF]
                     --producer-model MODEL [--producer-effort EFFORT] --reviewer-model MODEL
                     [--reviewer-effort EFFORT] --version VERSION
  sdrf_provenance.py supported
  sdrf_provenance.py line-endings IN OUT [--manifest MANIFEST --manifest-out MANIFEST_OUT]
  sdrf_provenance.py stamp-check BEFORE AFTER
  sdrf_provenance.py stamp PXD --before BEFORE --sdrf SDRF --manifest MANIFEST --version VERSION

`review` runs after each review of the pipeline. It writes <PXD>.provenance.json in the working
directory: a copy of RECORD (never written through, as it is another task's file) with the entry of the
step that produced the reviewed SDRF, then the review entry. STEP is how the SDRF came about:

  annotate  a new record: the annotate agent wrote the SDRF (agent sdrf-annotate, producer)
  import    a new record: an existing SDRF is reviewed as it is (pipeline sdrf-agentic-annotator,
            maintainer)
  refine    an import entry for BASELINE (the existing SDRF), then an annotate entry for the refined
            SDRF (agent sdrf-annotate, producer) with the cells changed from BASELINE. With RECORD (the
            published record of BASELINE) whose last sha256_after is the digest of BASELINE, RECORD is
            continued instead and gets no import entry, so the record starts with the published entries
            as dataset CI requires (`--base-record`); any other RECORD is set aside with a warning (the
            pipeline skips such a PXD before its agents run, so this is only a fallback).
            A refined SDRF that is BASELINE unchanged gets no annotate entry (sdrf-tools refuses an
            entry diffed from its own content).
  revise    RECORD continued: a revise entry with the cells changed from PREVIOUS (the SDRF that the
            last review covered). It addresses every open finding of the reviews of PREVIOUS without a
            resolution: the revise agent says what it did per finding only in prose (revision.md), so
            the record says that each finding was acted on, never that it was fixed. Every changed
            value gets one reason, a note naming those findings and revision.md, so the entry passes
            `provenance check --require-reasons`; which finding led to which cell stays in revision.md. A revise that left
            the SDRF as the record ends gets no entry (sdrf-tools refuses a changing step that changed
            nothing): only the review is appended, and when it is a PASS it addresses those findings
            instead (the same content passed an independent review); after a FAIL they stay open for
            the next revise.

The producer (annotate, refine, revise) and reviewer entries name the model and thinking effort of the
agent stage that ran them (`--producer-model`, `--producer-effort`, `--reviewer-model`, `--reviewer-effort`;
no effort when the stage runs at the runtime's default): for a revise, those of its round.
After the review entry, the verdict it records (PASS or FAIL) is written to recorded_verdict.txt, so the
pipeline routes and summarises the review as the record has it. When sdrf-tools refused the report, its
reason (one line) is written to recorded_refusal.txt, so the revise agent is told why the PASS counts as a FAIL.

The review entry takes the verdict, independence and findings from the report (`--review-report`). A
report in a markdown code fence (which readReview accepts) is unwrapped into review_report.json and passed
as the report, so its schema and artifact_sha256 are still checked. If `sdrf-tools` refuses the report
(it does not match the review-report schema, its artifact_sha256 is not the digest of the SDRF, or it is
not independent), the review is recorded as a FAIL, whatever the report says: it is not a valid
hash-bound review of this content, so the record must not count it as one. The entry keeps the report's
findings as the pipeline read them (a missing severity, category or location is `unspecified`), is
`--independent` only when the report says `reviewer_context.independent: true`, and its note gives the
reason and the report's own verdict. `provenance check --require-review` then fails unless a later review
passes. Exits 1 and writes no record when an entry cannot be written, or for `revise` without a RECORD;
the process logs a warning and carries on.

`supported` says whether the sdrf-tools on PATH has the `provenance` command: exit 0 when
`sdrf-tools provenance --help` works, 3 when sdrf-tools does not know the command (an image that predates
it), and 1 when the command is there but fails, or sdrf-tools does not run at all: a broken verifier is
not an older one.

`line-endings` copies IN to OUT with every CRLF and every lone CR turned into LF. The sdrf-tools of an image
built before bigbio/sdrf-skills sha-16421b6 reads an SDRF with only CRLF folded, so an SDRF whose rows end in a
lone CR cannot be diffed (`--diff-from`) by its `provenance append` (the pinned image's sdrf-tools folds a lone CR
like CRLF, bigbio/sdrf-skills#247); the pipeline turns such an SDRF into LF once, before its first review, so
that with either sdrf-tools every digest in the record is of the LF content. A missing final newline stays missing.
With --manifest, an evidence manifest whose artifact_sha256 is the digest of IN (as an sdrf-tools before
sha-16421b6 gives it: only CRLF folded) is written to MANIFEST_OUT bound to OUT instead; a manifest bound to anything else is not written.

`stamp-check` compares the SDRF before and after bin/sdrf_stamp.py. It prints the changed columns and the
number of changed cells as JSON ({"columns": [...], "cells_changed": n}) and exits 1 when the stamp changed
anything but `source name` and `comment[sdrf annotation tool]`, or the number of rows. Cells are compared
as raw TSV fields (quotes are content), columns are matched by name (case and surrounding space aside) and
their order among columns of that name, and rows by position.

`stamp` appends the stamp entry to <PXD>.provenance.json in the working directory (pipeline
sdrf-agentic-annotator, maintainer): the columns and cells that `stamp-check` reports, with `--diff-from
BEFORE` so that sdrf-tools refuses the entry unless BEFORE is the content the record ends with. A stamp
that changed nothing gets no entry. Exits 1 when the stamp changed other columns or the entry is refused.
"""
import argparse
import csv
import hashlib
import io
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

PIPELINE = "sdrf-agentic-annotator"
PRODUCER = "sdrf-annotate"
REVIEWER = "sdrf-adversarial-review"
VERDICT_FILE = "recorded_verdict.txt"
REFUSAL_FILE = "recorded_refusal.txt"
STAMP_COLUMNS = {"source name", "comment[sdrf annotation tool]"}


class ProvenanceError(Exception):
    """An entry could not be written."""


# --- supported ------------------------------------------------------------------------------------


def supported():
    """0: sdrf-tools has the provenance command; 3: it does not know it; 1: it is there but fails."""
    try:
        done = subprocess.run(["sdrf-tools", "provenance", "--help"], capture_output=True, text=True)
    except OSError as e:
        print(f"ERROR: sdrf-tools does not run: {e}", file=sys.stderr)
        return 1
    if done.returncode == 0:
        return 0
    message = (done.stderr or done.stdout).strip()
    if "invalid choice: 'provenance'" in message:
        print("sdrf-tools has no provenance command (an image before bigbio/sdrf-skills#244)", file=sys.stderr)
        return 3
    print(f"ERROR: `sdrf-tools provenance --help` failed (exit status {done.returncode}):\n{message}", file=sys.stderr)
    return 1


# --- line-endings ---------------------------------------------------------------------------------


def lf_line_endings(src, dst):
    """Copy SRC to DST with CRLF and lone CR as LF. Returns whether anything changed."""
    raw = Path(src).read_bytes()
    lf = raw.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    Path(dst).write_bytes(lf)
    return lf != raw


def rebind_manifest(manifest, manifest_out, src, dst, unscope=()):
    """Write MANIFEST to MANIFEST_OUT with artifact_sha256 moved from the digest of SRC to that of DST (its LF copy),
    when it is bound to SRC and the digests differ (an sdrf-tools that folds only CRLF). Only the digest's characters
    change, unless a claim's `scope` names a column in UNSCOPE (lowercase headers that DST no longer has): that claim
    loses its scope, as `manifest-scope` would fail it, and the manifest is written anew. A manifest bound to anything
    else is not written: it stays as it was. Returns whether it was written."""
    old, new = digest(src), digest(dst)
    raw = Path(manifest).read_bytes()
    try:
        body = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return False
    if old == new or not isinstance(body, dict) or body.get("artifact_sha256") != old:
        return False
    claims = body.get("claims")
    unscoped = [
        {k: v for k, v in c.items() if k != "scope"}
        if isinstance(c, dict) and isinstance(c.get("scope"), dict) and str(c["scope"].get("column", "")).strip().lower() in unscope
        else c
        for c in claims
    ] if isinstance(claims, list) else claims
    out = re.sub(rb'("artifact_sha256"\s*:\s*")' + old.encode() + rb'(")', rb"\g<1>" + new.encode() + rb"\g<2>", raw)
    if unscoped != claims:
        out = (json.dumps({**body, "artifact_sha256": new, "claims": unscoped}, indent=2) + "\n").encode()
    elif json.loads(out.decode("utf-8-sig")) != {**body, "artifact_sha256": new}:
        out = (json.dumps({**body, "artifact_sha256": new}, indent=2) + "\n").encode()
    Path(manifest_out).write_bytes(out)
    return True


# --- stamp-check ----------------------------------------------------------------------------------


def read_table(path):
    # Any line ending (CRLF, or CR alone) is a row break, as in bin/sdrf_stamp.py
    text = Path(path).read_bytes().decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    return [row for row in csv.reader(io.StringIO(text), delimiter="\t", quoting=csv.QUOTE_NONE) if row]


def column_keys(header):
    """(name, occurrence) per column, so repeated columns are told apart by their order."""
    seen = {}
    keys = []
    for name in header:
        n = name.strip().lower()
        keys.append((n, seen.get(n, 0)))
        seen[n] = seen.get(n, 0) + 1
    return keys


def cell(row, i):
    return row[i] if i is not None and i < len(row) else None


def stamp_changes(before, after):
    """(changes, problems): the columns and cells the stamp changed, and what it may not change."""
    old, new = read_table(before), read_table(after)
    if not old or not new:
        return None, ["an SDRF is empty"]
    old_at = {k: i for i, k in enumerate(column_keys(old[0]))}
    new_keys = column_keys(new[0])
    new_at = {k: i for i, k in enumerate(new_keys)}
    problems = []
    if len(old) != len(new):
        problems.append(f"the number of rows changed from {len(old) - 1} to {len(new) - 1}")
    removed = [old[0][i] for k, i in old_at.items() if k not in new_at]
    if removed:
        problems.append("columns removed: " + ", ".join(removed))
    columns = []
    cells = 0
    for j, key in enumerate(new_keys):
        i = old_at.get(key)
        changed = sum(cell(o, i) != cell(n, j) for o, n in zip(old[1:], new[1:]))
        if changed or i is None or old[0][i] != new[0][j]:
            columns.append(new[0][j])
            cells += changed
    other = [c for c in columns if c.strip().lower() not in STAMP_COLUMNS]
    if other:
        problems.append("columns other than source name and comment[sdrf annotation tool] changed: " + ", ".join(other))
    return {"columns": columns, "cells_changed": cells}, problems


# --- review ---------------------------------------------------------------------------------------


def append(sdrf, record, *args):
    """Run `sdrf-tools provenance append`; raise ProvenanceError with its message when it refuses."""
    cmd = ["sdrf-tools", "provenance", "append", str(sdrf), "--record", str(record), *map(str, args)]
    done = subprocess.run(cmd, capture_output=True, text=True)
    if done.returncode != 0:
        raise ProvenanceError((done.stderr or done.stdout).strip() or f"exit status {done.returncode}")
    print(done.stdout.strip())


def report_text(path):
    """The report text as the pipeline reads it (readReview): a markdown code fence around it removed."""
    text = Path(path).read_text(encoding="utf-8-sig", errors="replace").strip()
    if text.startswith("```"):
        text = re.sub(r"```$", "", re.sub(r"^```[A-Za-z]*", "", text, count=1), count=1).strip()
    return text


def read_report(path):
    """The report as the pipeline reads it (readReview): JSON, possibly in a markdown code fence."""
    try:
        report = json.loads(report_text(path))
    except json.JSONDecodeError:
        return None
    return report if isinstance(report, dict) else None


def digest(path):
    """The SDRF digest of sdrf-tools: SHA-256 of the content with CRLF folded to LF. An sdrf-tools from sdrf-skills
    sha-16421b6 on folds a lone CR too: the two agree for every SDRF without a lone CR."""
    return hashlib.sha256(Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def report_findings(report):
    findings = report.get("findings") if report else None
    result = []
    for f in findings if isinstance(findings, list) else []:
        if not isinstance(f, dict):
            continue
        field = {k: (str(f.get(k)).strip() if f.get(k) not in (None, "") else "") or "unspecified" for k in ("severity", "category", "location")}
        field["severity"] = field["severity"].lower()
        result.append({**field, "resolution": "open"})
    return result


def revise_reason(pxd, addresses):
    """The reason of every value a revise changed (`--reason-default`): the agent ties cells to findings only in prose."""
    which = f"the open review findings {', '.join(addresses)}" if addresses else "the review of the previous SDRF (no open finding)"
    return f"note:revise acting on {which}; what changed for which finding is in {pxd}.revision.md"


def open_findings(record_path, version):
    """ENTRY:FINDING of the open findings of this pipeline's reviews of the content the record ends with.

    These are the reviews after the last entry that changed the content (more than one when a revise
    changed nothing and so got no entry), by REVIEWER of this pipeline version: earlier reviews of a
    published record are not this run's to act on. A finding that a later entry addresses is left out."""
    entries = json.loads(Path(record_path).read_text(encoding="utf-8-sig")).get("entries") or []
    addressed = {(a.get("entry"), a.get("finding")) for e in entries for a in e.get("addresses", [])}
    result = []
    for entry in reversed(entries):
        if entry.get("step") != "review":
            break
        actor = entry.get("actor", {})
        if actor.get("name") != REVIEWER or actor.get("version") != version:
            break
        findings = entry.get("review", {}).get("findings", [])
        for k, finding in enumerate(findings):
            if finding.get("resolution", "open") == "open" and not {(entry["index"], k), (entry["index"], finding.get("id"))} & addressed:
                result.append(f"{entry['index']}:{k}")
    return sorted(result, key=lambda a: tuple(map(int, a.split(":"))))


def effort(value):
    """The --effort arguments of an actor: none when the stage runs at the runtime's default effort."""
    return ["--effort", value] if value else []


def recorded_verdict(record_path):
    """The verdict of the last entry of a record when it is a review, else None."""
    entries = json.loads(Path(record_path).read_text(encoding="utf-8-sig")).get("entries") or []
    last = entries[-1] if entries and isinstance(entries[-1], dict) else {}
    return (last.get("review") or {}).get("verdict") if last.get("step") == "review" else None


def last_digest(record_path):
    """The sha256_after of the last entry of a record, or None."""
    entries = json.loads(Path(record_path).read_text(encoding="utf-8-sig")).get("entries") or []
    return entries[-1].get("sha256_after") if entries and isinstance(entries[-1], dict) else None


def refusal(error):
    return str(error).removeprefix("error: ").splitlines()[0]


def append_review(args, record, actor, unchanged=False):
    """The review entry. After a revise that changed nothing (`unchanged`), a PASS addresses the open
    findings of the earlier reviews of the same content, which no revise entry could address."""
    report = read_report(args.review)
    addresses = []
    if unchanged and report is not None and str(report.get("verdict", "")).strip().upper() == "PASS":
        addresses = open_findings(record, args.version)
    extra = []
    if addresses:
        entries = sorted({a.split(":")[0] for a in addresses}, key=int)
        extra = ["--addresses", *addresses]
        print(f"{args.pxd}: the review passed the SDRF that the revise left unchanged; it addresses the open "
              f"findings of entries[{', '.join(entries)}]")
    unchanged_note = (f"the revise before this review changed nothing (see {args.pxd}.revision.md); this PASS of the "
                      "same content addresses the open findings of the earlier reviews of it") if addresses else None
    report_args = ["--step", "review", *actor, "--evidence", args.manifest, *extra]
    try:
        append(args.sdrf, record, *report_args, "--review-report", args.review, *(["--note", unchanged_note] if unchanged_note else []))
        return
    except ProvenanceError as e:
        reason = refusal(e)
    raw = Path(args.review).read_text(encoding="utf-8-sig", errors="replace").strip()
    if report is not None and raw.startswith("```"):
        # readReview accepts a fenced report: pass the JSON inside, so that sdrf-tools still checks it
        plain = Path("review_report.json")
        plain.write_text(report_text(args.review) + "\n", encoding="utf-8")
        note = f"report_sha256 is the digest of the JSON inside the code fence of {Path(args.review).name}"
        if unchanged_note:
            note += "; " + unchanged_note
        try:
            append(args.sdrf, record, *report_args, "--review-report", plain, "--note", note)
            return
        except ProvenanceError as e:
            reason = refusal(e)
    verdict = str(report.get("verdict", "")).strip().upper() if report else ""
    context = report.get("reviewer_context") if report else None
    independent = isinstance(context, dict) and context.get("independent") is True
    findings_file = Path("review_findings.json")
    findings_file.write_text(json.dumps(report_findings(report), indent=2) + "\n", encoding="utf-8")
    note = (f"recorded as FAIL: sdrf-tools refused the review report ({reason}), so it is not a valid review of "
            f"this content; the report's own verdict: {verdict or 'unreadable'}")
    Path(REFUSAL_FILE).write_text(" ".join(reason.split())[:500] + "\n", encoding="utf-8")
    print(f"WARNING: {args.pxd}: review {note}", file=sys.stderr)
    append(
        args.sdrf, record, "--step", "review", *actor, "--verdict", "FAIL", *(["--independent"] if independent else []),
        "--findings", findings_file, "--evidence", args.manifest, "--note", note[:2000],
    )


def continues(record, baseline):
    """Whether a published record ends with the content of BASELINE."""
    try:
        entries = json.loads(Path(record).read_text(encoding="utf-8-sig")).get("entries") or []
    except (OSError, ValueError, AttributeError):
        return False
    return bool(entries) and isinstance(entries[-1], dict) and entries[-1].get("sha256_after") == digest(baseline)


def review(args):
    record = Path(f"{args.pxd}.provenance.json")
    producer = ["--actor-kind", "agent", "--actor-name", PRODUCER, "--role", "producer", "--model", args.producer_model, *effort(args.producer_effort), "--version", args.version]
    pipeline = ["--actor-kind", "pipeline", "--actor-name", PIPELINE, "--role", "maintainer", "--version", args.version]
    reviewer = ["--actor-kind", "agent", "--actor-name", REVIEWER, "--role", "reviewer", "--model", args.reviewer_model, *effort(args.reviewer_effort), "--version", args.version]
    step = args.step
    unchanged = False
    # Read the earlier record before writing ours: it can be staged under the same name, as a link
    earlier = Path(args.record).read_bytes() if args.record else None
    record.unlink(missing_ok=True)
    if earlier is not None:
        record.write_bytes(earlier)
    if step == "revise":
        if not record.exists():
            raise ProvenanceError("no record from the earlier review to continue")
        unchanged = last_digest(record) == digest(args.sdrf)
        if unchanged:
            # sdrf-tools refuses a revise that changed nothing; the review below covers the same content
            print(f"{args.pxd}: the revise changed nothing in the SDRF; no revise entry")
        else:
            addresses = open_findings(record, args.version)
            append(args.sdrf, record, "--step", "revise", *producer, "--diff-from", args.previous, "--evidence", args.manifest, *(["--addresses", *addresses] if addresses else []),
                   "--reason-default", revise_reason(args.pxd, addresses))
    elif step == "refine":
        if not args.baseline:
            raise ProvenanceError("--step refine needs --baseline")
        with tempfile.TemporaryDirectory() as tmp:
            # The record names the SDRF it is for: the baseline goes under that name
            base = Path(tmp) / Path(args.sdrf).name
            base.write_bytes(Path(args.baseline).read_bytes())
            if record.exists() and not continues(record, base):
                print(f"WARNING: {args.pxd}: the published provenance record does not end with the existing SDRF; "
                      "starting a new record with an import entry", file=sys.stderr)
                record.unlink()
            if not record.exists():
                append(base, record, "--step", "import", *pipeline, "--dataset", args.pxd, "--note", "the existing SDRF that refine mode starts from")
            if digest(args.sdrf) == digest(base):
                # sdrf-tools refuses an annotate entry diffed from its own content
                print(f"{args.pxd}: the refined SDRF is the existing SDRF unchanged; no annotate entry")
            else:
                append(args.sdrf, record, "--step", "annotate", *producer, "--diff-from", base, "--evidence", args.manifest, "--note", "refine mode: the existing SDRF re-annotated (existing annotation: fix)")
    elif record.exists():
        raise ProvenanceError(f"--record continues a record only with --step revise or refine, not {step}")
    elif step == "annotate":
        append(args.sdrf, record, "--step", "annotate", *producer, "--evidence", args.manifest)
    elif step == "import":
        append(args.sdrf, record, "--step", "import", *pipeline, "--evidence", args.manifest, "--note", "existing SDRF reviewed by the pipeline as it is (--review_existing)")
    append_review(args, record, reviewer, unchanged)
    verdict = recorded_verdict(record)
    if verdict:
        Path(VERDICT_FILE).write_text(verdict + "\n", encoding="utf-8")


def stamp(args):
    changes, problems = stamp_changes(args.before, args.sdrf)
    if problems:
        raise ProvenanceError("; ".join(problems))
    if not changes["columns"]:
        print(f"{args.pxd}: the stamp changed nothing; no stamp entry")
        return
    pipeline = ["--actor-kind", "pipeline", "--actor-name", PIPELINE, "--role", "maintainer", "--version", args.version]
    append(
        args.sdrf, Path(f"{args.pxd}.provenance.json"), "--step", "stamp", *pipeline, "--diff-from", args.before,
        "--columns", *changes["columns"], "--cells-changed", changes["cells_changed"], "--evidence", args.manifest,
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    r = sub.add_parser("review")
    r.add_argument("pxd")
    r.add_argument("--step", required=True, choices=["annotate", "import", "refine", "revise"])
    r.add_argument("--sdrf", required=True)
    r.add_argument("--manifest", required=True)
    r.add_argument("--review", required=True)
    r.add_argument("--record")
    r.add_argument("--previous")
    r.add_argument("--baseline")
    r.add_argument("--producer-model", required=True)
    r.add_argument("--producer-effort")
    r.add_argument("--reviewer-model", required=True)
    r.add_argument("--reviewer-effort")
    r.add_argument("--version", required=True)
    sub.add_parser("supported")
    e = sub.add_parser("line-endings")
    e.add_argument("src")
    e.add_argument("dst")
    e.add_argument("--manifest")
    e.add_argument("--manifest-out")
    s = sub.add_parser("stamp-check")
    s.add_argument("before")
    s.add_argument("after")
    t = sub.add_parser("stamp")
    t.add_argument("pxd")
    t.add_argument("--before", required=True)
    t.add_argument("--sdrf", required=True)
    t.add_argument("--manifest", required=True)
    t.add_argument("--version", required=True)
    args = parser.parse_args(argv)

    if args.command == "supported":
        return supported()
    if args.command == "line-endings":
        if lf_line_endings(args.src, args.dst):
            print(f"{args.src}: CR line endings turned into LF")
        if args.manifest and args.manifest_out and rebind_manifest(args.manifest, args.manifest_out, args.src, args.dst):
            print(f"{args.manifest}: artifact_sha256 moved to the LF copy")
        return 0
    if args.command == "stamp-check":
        changes, problems = stamp_changes(args.before, args.after)
        if problems:
            print("ERROR: the stamp may change only source name and comment[sdrf annotation tool]: " + "; ".join(problems), file=sys.stderr)
            return 1
        print(json.dumps(changes))
        return 0
    if args.command == "stamp":
        try:
            stamp(args)
        except ProvenanceError as e:
            print(f"ERROR: no stamp entry for {args.pxd}: {e}", file=sys.stderr)
            return 1
        return 0
    if args.step == "revise" and not args.previous:
        parser.error("--step revise needs --previous")
    Path(VERDICT_FILE).unlink(missing_ok=True)
    Path(REFUSAL_FILE).unlink(missing_ok=True)
    try:
        review(args)
    except ProvenanceError as e:
        Path(f"{args.pxd}.provenance.json").unlink(missing_ok=True)
        Path(VERDICT_FILE).unlink(missing_ok=True)
        Path(REFUSAL_FILE).unlink(missing_ok=True)
        print(f"WARNING: no provenance record for {args.pxd}: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
