#!/usr/bin/env python3
"""Name this pipeline in `comment[sdrf annotation tool]` of an SDRF and name its samples.

usage: sdrf_stamp.py IN.sdrf.tsv OUT.sdrf.tsv PIPELINE_VERSION [PXD NAMES.tsv]

The tool value is `NT=sdrf-agentic-annotator;VV=v<version>`, a form the template accepts. The agents often
write `manual curation`, which is wrong for an SDRF that a model produced. If the column is missing,
it is added after the last `comment[sdrf template]` column, or, with no template column, before the first
`factor value[...]` column (factor values come last), else at the end. The SDRF 2.0.0 declarations
(`comment[sdrf version]`, the core templates, `comment[tool metadata]`) are set before the review, by
bin/sdrf_declare.py: the stamp may change only the tool column and the sample names.

With PXD and NAMES.tsv, the samples are renamed to `<PXD>-Sample-<n>`: every distinct `source name` gets
the next number in the order it first appears, so rows of one sample (fractions, replicate runs, labels)
keep one name. NAMES.tsv lists the original name of each sample next to its new name. Nothing else in the
file changes: cells are read and written as raw TSV fields, so quotes in a cell are kept as they are. Blank
lines are dropped (sdrf-tools does not read them as rows), and the file is written with LF line endings.
A stamp that changes no column and no cell writes the input bytes unchanged instead: it gets no provenance
entry, so the file must keep the digest of the reviewed content.
"""
import copy
import csv
import io
import sys

COLUMN = "comment[sdrf annotation tool]"
SOURCE = "source name"


def stamp(rows, version):
    header, body = rows[0], rows[1:]
    value = f"NT=sdrf-agentic-annotator;VV=v{version}"
    if COLUMN in header:
        i = header.index(COLUMN)
    else:
        templates = [n for n, h in enumerate(header) if h == "comment[sdrf template]"]
        # Without a template column, before the factor values: they must stay the last columns
        factors = [n for n, h in enumerate(header) if h.strip().lower().startswith("factor value[")]
        i = (templates[-1] + 1) if templates else (factors[0] if factors else len(header))
        header.insert(i, COLUMN)
        for row in body:
            row.insert(i, "")
    for row in body:
        row[i] = value
    return [header] + body


def name_samples(rows, pxd):
    """Rename the samples to <pxd>-Sample-<n>. Returns the rows and the (original name, new name) pairs."""
    header, body = rows[0], rows[1:]
    if SOURCE not in header:
        return rows, []
    i = header.index(SOURCE)
    names = {}
    for row in body:
        original = row[i]
        if original not in names:
            names[original] = f"{pxd}-Sample-{len(names) + 1}"
        row[i] = names[original]
    return [header] + body, list(names.items())


if __name__ == "__main__":
    src, dst, version = sys.argv[1:4]
    with open(src, newline="") as f:
        text = f.read()
    # Any line ending (CRLF, or CR alone) is a row break; the stamped file is written with LF. Blank lines
    # are dropped, as sdrf_provenance.py stamp-check and sdrf-tools read the table without them.
    rows = [row for row in csv.reader(io.StringIO(text.replace("\r\n", "\n").replace("\r", "\n")), delimiter="\t", quoting=csv.QUOTE_NONE) if row]
    reviewed = copy.deepcopy(rows)
    rows = stamp(rows, version)
    pairs = []
    if len(sys.argv) > 5:
        rows, pairs = name_samples(rows, sys.argv[4])
    if rows == reviewed:
        # No column or cell changed: no stamp entry follows, so blank lines and line endings must not change either
        with open(src, "rb") as f, open(dst, "wb") as g:
            g.write(f.read())
    else:
        with open(dst, "w", newline="") as f:
            csv.writer(f, delimiter="\t", lineterminator="\n", quoting=csv.QUOTE_NONE, quotechar=None).writerows(rows)
    if rows != reviewed and text and not text.endswith(("\n", "\r")):
        # Keep a missing final newline missing: the provenance digest counts it, and a stamp that
        # only added it would change the file without changing a cell.
        with open(dst, "r+b") as f:
            f.seek(-1, 2)
            f.truncate()
    if len(sys.argv) > 5:
        with open(sys.argv[5], "w", newline="") as f:
            csv.writer(f, delimiter="\t", lineterminator="\n").writerows([["original source name", SOURCE]] + [list(p) for p in pairs])
