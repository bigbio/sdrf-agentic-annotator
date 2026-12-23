#!/usr/bin/env python3
"""Prefill what the PRIDE record already states, so the annotate agent starts from verified facts.

usage: sdrf_prefill.py EVIDENCE_DIR OUTPUT.json [DISSOCIATION.json]

Reads evidence/pride.json and evidence/files.json (written by `sdrf-tools fetch`) and writes
<PXD>.prefill.json. Every value comes from a structured field of the record or from the digest
sentences of its protocols (the enzyme dictionary of sdrf-tools), never from a model. Each entry
names its source. A value the record does not state is left out; a value found only by a pattern
in the free text has `"basis": "text"` and the agent has to confirm it. A labelling reagent (TMT, iTRAQ, SILAC) also comes from the record's
modification list and from a deposited MaxQuant mqpar.xml (`"basis": "params"`); `label free sample` is only the default when none of them names one.
"""
import json
import re
import sys
from pathlib import Path

import sdrf_label
from tools.record_reconcile import proteases_in_record, prose

# Accessions of the enzymes that sdrf-skills writes in its own examples; the others get a name only.
ENZYME_ACCESSION = {"Trypsin": "MS:1001251", "Lys-C": "MS:1001309", "Chymotrypsin": "MS:1001306"}

LABELS = (
    (r"\bTMT\s*-?\s*(\d+)\s*-?\s*plex\b|\bTMT\s*-?\s*(\d+)\b", "TMT"),
    (r"\bTMT\b", "TMT"),
    (r"\biTRAQ\s*-?\s*(\d+)?(?:\s*-?\s*plex)?", "iTRAQ"),
    (r"\bSILAC\b", "SILAC"),
    (r"\bdimethyl(?:ation|\s+label\w*)", "dimethyl"),
)
ACQUISITION = (
    (r"\bDIA\b|data[- ]independent|\bSWATH\b|\bdiaPASEF\b", "DIA"),
    (r"\bDDA\b|data[- ]dependent", "DDA"),
)
# Deposited search outputs that `sdrf-tools search-params` can read
SEARCH_PARAMS = re.compile(r"(^|/)(mqpar\.xml|parameters\.txt|fragger\.params|summary\.txt)$|\.(msf|pdresult)$|diann.*\.log$|report\.log\.txt$", re.IGNORECASE)
# Record values that name no tissue are never a prefilled organism part (the corpus rule of `sdrf-tools rules`);
# `not applicable` is left to the agent, which knows whether the organism has anatomical parts.
try:
    from tools.organism_part import BLOCKED as PLACEHOLDER_PARTS
except ImportError:  # a pinned sdrf-skills that predates the rule
    PLACEHOLDER_PARTS = {"", "not available", "cell culture", "cell", "cells", "cell line", "primary cell", "culture medium",
                         "cell suspension culture"}
PLACEHOLDER_PARTS = set(PLACEHOLDER_PARTS) | {"not applicable"}
RESULT_FILES = re.compile(r"\.(mzid|mztab)(\.gz)?$|\.pride\.mztab\.gz$|\.xml(\.gz)?$", re.IGNORECASE)


def cv(term):
    return {"name": term.get("name"), "accession": term.get("accession")}


def fact(value, source, basis="record", **extra):
    return {"value": value, "source": source, "basis": basis, **extra}


def organisms(record):
    """NEWT ids are NCBI taxonomy ids; 'Homo sapiens (human)' becomes 'Homo sapiens'."""
    out = []
    for o in record.get("organisms") or []:
        taxon = re.sub(r"\s*\(.*\)\s*$", "", o.get("name") or "")
        acc = o.get("accession") or ""
        out.append(fact(taxon, "pride.json:organisms", accession=("NCBITaxon:" + acc.split(":")[1]) if acc.startswith("NEWT:") else acc))
    return out


def text_hits(patterns, text):
    found = []
    for pat, label in patterns:
        m = re.search(pat, text, re.IGNORECASE)
        if m and label not in [f["value"] for f in found]:
            found.append(fact(label, "text", "text", match=m.group(0)))
    return found


def files(evidence):
    listing = json.loads((evidence / "files.json").read_text())
    runs, other = listing.get("files") or [], listing.get("other_files") or []
    return {
        "run_files": runs,
        "run_count": len(runs),
        "search_parameter_files": [f for f in other if SEARCH_PARAMS.search(f)],
        "result_files": [f for f in other if RESULT_FILES.search(f)],
        "other_files": other,
        "urls": {k: v for k, v in (listing.get("urls") or {}).items() if SEARCH_PARAMS.search(k)},
    }


def dissociation_facts(path):
    """The fragmentation method that bin/raw_dissociation.py read from the deposited RAW files, as facts with basis `raw`."""
    if not path or not Path(path).exists():
        return []
    data = json.loads(Path(path).read_text())
    value = data.get("value")
    if not value:
        return []
    files = [f["file"] for f in data.get("files", []) if f.get("types")]
    evidence = [line for f in data.get("files", []) for line in f.get("evidence", [])][:4]
    return [fact(sdrf, "instrument method embedded in " + ", ".join(files), "raw", confidence=value["confidence"], ambiguous=value["ambiguous"], evidence=evidence) for sdrf in value["sdrf"]]


def prefill(evidence, dissociation=None, params=None):
    evidence = Path(evidence)
    record = json.loads((evidence / "pride.json").read_text())
    protocols = prose(record, "sampleProcessingProtocol", "dataProcessingProtocol", "projectDescription", "title")
    enzymes = [fact(name, "protocol digest sentences", "text", accession=ENZYME_ACCESSION.get(name)) for name in proteases_in_record(record)]
    labels = text_hits(LABELS, protocols) + [fact(q.get("name"), "pride.json:quantificationMethods", accession=q.get("accession")) for q in record.get("quantificationMethods") or []]
    # Labelling named by a structured field or a deposited search-parameter file, in classes the text hits did not already give.
    seen = set().union(*[sdrf_label.label_classes(f["value"]) for f in labels]) if labels else set()
    for cls in sorted(sdrf_label.record_classes(record) - seen):
        labels.append(fact(sdrf_label.NAMES[cls], "pride.json:identifiedPTMStrings"))
        seen.add(cls)
    for cls in sorted(set(params or ()) - seen):
        labels.append(fact(sdrf_label.NAMES[cls], "search-parameter file (mqpar.xml)", "params"))
    return {
        "accession": record.get("accession"),
        "generated_by": "bin/sdrf_prefill.py",
        "note": "Values from the PRIDE record (basis 'record') are stated by the submitter's deposit. Values with basis 'text' were found by a pattern in the free text: confirm them. A field that is missing here was not stated; do not assume it.",
        "organism": organisms(record),
        "instrument": [fact(i.get("name"), "pride.json:instruments", accession=i.get("accession")) for i in record.get("instruments") or []],
        "organism_part": [fact(p.get("name"), "pride.json:organismParts", accession=p.get("accession")) for p in record.get("organismParts") or []
                          if (p.get("name") or "").strip().lower() not in PLACEHOLDER_PARTS],
        "disease": [fact(d.get("name"), "pride.json:diseases", accession=d.get("accession")) for d in record.get("diseases") or []],
        "experiment_type": [fact(e.get("name"), "pride.json:experimentTypes", accession=e.get("accession")) for e in record.get("experimentTypes") or []],
        "cleavage_agent": enzymes,
        "label": labels or [fact("label free sample", "no labelling keyword in the record", "absence")],
        "acquisition": text_hits(ACQUISITION, protocols),
        "dissociation_method": dissociation_facts(dissociation),
        "modifications_reported": [fact(m.get("name"), "pride.json:identifiedPTMStrings", accession=m.get("accession")) for m in record.get("identifiedPTMStrings") or []],
        "files": files(evidence),
    }


if __name__ == "__main__":
    out = prefill(sys.argv[1], sys.argv[3] if len(sys.argv) > 3 else None, sdrf_label.params_classes(Path(sys.argv[1]) / "files.json"))
    Path(sys.argv[2]).write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n")
    print(f"wrote {sys.argv[2]}: {len(out['organism'])} organism, {len(out['instrument'])} instrument, {len(out['cleavage_agent'])} enzyme, {out['files']['run_count']} run files")
