#!/usr/bin/env python3
"""Declare SDRF 2.0.0 in an SDRF that an agent wrote, before it is reviewed.

usage: sdrf_declare.py IN.sdrf.tsv OUT.sdrf.tsv [--manifest MANIFEST --manifest-out MANIFEST_OUT]
                       [--validation VALIDATION --validation-out VALIDATION_OUT]

The specification is 2.0.0 (README.adoc, Migrating from 1.x to 2.0.0), and 2.0.0 rules apply whatever a file
declares. Agents still copy 1.x declarations from a baseline or an older SDRF, so:

- every `comment[sdrf version]` cell that is empty or declares a 1.x version becomes `v2.0.0`; a file with no
  such column gets one before its first `comment[sdrf template]` column (else before its factor values);
- a core template (base, sample-metadata, ms-proteomics) declared at 1.x in `comment[sdrf template]` becomes
  v2.0.0, in the form it was written in (`NT=ms-proteomics;VV=v2.0.0`, `ms-proteomics v2.0.0`); every other
  template keeps its version (`human v1.1.0` is current);
- the lesSDRF column `comment[tool metadata]` becomes `comment[sdrf annotation tool]`, values kept (the stamp
  writes this pipeline there); a file that has both drops `comment[tool metadata]`, after moving its value into
  each row whose `comment[sdrf annotation tool]` is empty, `not available` or `not applicable`.

This runs before the review, not in the stamp: the reviewer then sees the declarations it passes, and the agent's
provenance entry covers them (sdrf-tools refuses a stamp entry that changes any column but `source name` and
`comment[sdrf annotation tool]`). Nothing else changes; cells are read and written as raw TSV fields. A file that
needs no change is copied byte for byte. Otherwise it is written with LF line endings, blank lines dropped and a
missing final newline kept missing, as bin/sdrf_stamp.py does. With --manifest, an evidence manifest bound to IN
(its artifact_sha256 is the digest of IN) is written to MANIFEST_OUT bound to OUT; one bound to anything else, or
an unchanged file, writes no MANIFEST_OUT. A claim of that manifest whose `scope` is on `comment[tool metadata]` loses
its scope: `sdrf-tools manifest-scope` would find no such column in OUT, and it refuses a scope on
`comment[sdrf annotation tool]`. With --validation, the agent's validation output of IN is written to VALIDATION_OUT
followed by the output and exit code of `parse_sdrf validate-sdrf` on OUT, when OUT differs from IN.
"""
import argparse
import csv
import io
import re
import subprocess
import sys
from pathlib import Path

import sdrf_provenance

VERSION = "comment[sdrf version]"
TEMPLATE = "comment[sdrf template]"
TOOL = "comment[sdrf annotation tool]"
LEGACY_TOOL = "comment[tool metadata]"
EMPTY_TOOL = {"", "not available", "not applicable"}
SPEC = "v2.0.0"
CORE_TEMPLATES = {"base", "sample-metadata", "ms-proteomics"}
MAJOR = re.compile(r"^v?(\d+)\.", re.I)
VV = re.compile(r"(^|;)(\s*VV\s*=\s*)([^;]*)", re.I)
NT = re.compile(r"(?:^|;)\s*NT\s*=\s*([^;]*)", re.I)


def major(version):
    m = MAJOR.match(version.strip())
    return int(m.group(1)) if m else None


def declare_template(value):
    """VALUE with a core template at 1.x raised to v2.0.0; any other value as it is."""
    if "=" in value:
        name = NT.search(value)
        version = VV.search(value)
        if not name or not version or name.group(1).strip().lower() not in CORE_TEMPLATES:
            return value
        if major(version.group(3)) is None or major(version.group(3)) >= 2:
            return value
        return value[:version.start(3)] + SPEC + value[version.end(3):]
    parts = value.split()
    if len(parts) == 2 and parts[0].lower() in CORE_TEMPLATES and major(parts[1]) is not None and major(parts[1]) < 2:
        return value.replace(parts[1], SPEC, 1)
    return value


def declare(rows):
    header, body = rows[0], rows[1:]
    names = [h.strip().lower() for h in header]
    if LEGACY_TOOL in names:
        i = names.index(LEGACY_TOOL)
        if TOOL in names:
            j = names.index(TOOL)
            for row in body:
                # Keep a legacy value where the 2.0.0 column says nothing
                if i < len(row) and j < len(row) and row[j].strip().lower() in EMPTY_TOOL:
                    row[j] = row[i]
            for row in [header] + body:
                if i < len(row):
                    del row[i]
            del names[i]
        else:
            header[i] = TOOL
            names[i] = TOOL
    if VERSION not in names:
        i = next((n for n, h in enumerate(names) if h == TEMPLATE), None)
        if i is None:
            i = next((n for n, h in enumerate(names) if h.startswith("factor value[")), len(header))
        for row in [header] + body:
            row.insert(i, VERSION if row is header else "")
        names.insert(i, VERSION)
    for n, name in enumerate(names):
        for row in body:
            if n >= len(row):
                continue
            if name == VERSION and (not row[n].strip() or (major(row[n]) is not None and major(row[n]) < 2)):
                row[n] = SPEC
            elif name == TEMPLATE:
                row[n] = declare_template(row[n])
    return [header] + body


def validate(path):
    """Exit code and output of `parse_sdrf validate-sdrf` on PATH (with the OLS cache only, as SDRF_STAMP runs it)."""
    try:
        p = subprocess.run(["parse_sdrf", "validate-sdrf", "--sdrf_file", str(path), "--use_ols_cache_only"], capture_output=True, text=True, timeout=1800)
    except (OSError, subprocess.SubprocessError) as e:
        return "not run", f"{type(e).__name__}: {e}"
    return p.returncode, (p.stdout + p.stderr).strip()


def read_rows(text):
    # Any line ending (CRLF, or CR alone) is a row break; blank lines are dropped, as in bin/sdrf_stamp.py
    return [row for row in csv.reader(io.StringIO(text.replace("\r\n", "\n").replace("\r", "\n")), delimiter="\t", quoting=csv.QUOTE_NONE) if row]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("src")
    parser.add_argument("dst")
    parser.add_argument("--manifest")
    parser.add_argument("--manifest-out")
    parser.add_argument("--validation")
    parser.add_argument("--validation-out")
    args = parser.parse_args(argv)
    raw = Path(args.src).read_bytes()
    text = raw.decode("utf-8")
    rows = read_rows(text)
    if not rows:
        Path(args.dst).write_bytes(raw)
        return 0
    before = [list(r) for r in rows]
    legacy = LEGACY_TOOL in [h.strip().lower() for h in rows[0]]
    rows = declare(rows)
    if rows == before:
        Path(args.dst).write_bytes(raw)
        return 0
    out = io.StringIO()
    csv.writer(out, delimiter="\t", lineterminator="\n", quoting=csv.QUOTE_NONE, quotechar=None).writerows(rows)
    written = out.getvalue()
    if text and not text.endswith(("\n", "\r")):
        written = written[:-1]
    Path(args.dst).write_bytes(written.encode("utf-8"))
    if args.manifest and args.manifest_out:
        sdrf_provenance.rebind_manifest(args.manifest, args.manifest_out, args.src, args.dst, unscope={LEGACY_TOOL} if legacy else ())
    if args.validation and args.validation_out:
        code, output = validate(args.dst)
        text = Path(args.validation).read_text(encoding="utf-8", errors="replace").rstrip("\n")
        Path(args.validation_out).write_text(
            f"{text}\n\n## parse_sdrf validate-sdrf on the SDRF with the SDRF 2.0.0 declarations of the pipeline (exit {code})\n\n"
            f"The output above is of the SDRF before the pipeline changed its declarations; this is of the file as reviewed.\n\n{output}\n",
            encoding="utf-8",
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
