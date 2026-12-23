#!/usr/bin/env python3
"""Experimental-design hints from the public PRIDE QC export, as Markdown for the evidence sheet and the checks.

usage: sdrf_qc_design.py sheet PROJECT_DIR           hints for the annotate agent's evidence sheet
       sdrf_qc_design.py compare PROJECT_DIR SDRF    advisory notes for the reviewer

PROJECT_DIR is one project folder of the export: `project.json` (summary, runs[], failedRuns) and, per run,
`<file>.mzQC`. From each mzQC only the design-related metrics are kept: the inferred acquisition method, the
TMT/iTRAQ reporter-ion evidence (centroid spectra, and the profile spectra the centroid metric skips) and the
high-support putative modification mass shifts. The export marks this evidence as exploratory, not for SDRF
write-back, so the sheet says so and the reviewer gets advisory notes only. Nothing here ever fails: with no
or unreadable files the output is empty.
"""
import collections
import csv
import json
import re
import statistics
import sys
from pathlib import Path

from sdrf_qc import _acq_kind, _key, _nt

POSITIVE = 0.2  # a run is reporter-positive for a reagent set when this fraction of its evaluated spectra is
SIGNAL = 0.1  # a channel carries signal when it has this fraction of the hits of the set's strongest channel
CENTROID = "TMT reporter-ion channel evidence"
PROFILE = "TMT experimental profile reporter-ion evidence"
SHIFTS = "putative modification mass shifts"
ACQUISITION = "acquisition method inference evidence"
LABEL_TOLERANCE = 0.005  # Da
# Precursor mass differences between the same peptide in two label states
LABEL_PAIRS = [
    ("SILAC Lys+4 (2H4) or dimethyl light/medium", 4.0251),
    ("dimethyl medium/heavy", 4.0193),
    ("SILAC Arg+6 or Lys+6 (13C6)", 6.0201),
    ("SILAC Lys+8 (13C6 15N2)", 8.0142),
    ("dimethyl light/heavy", 8.0444),
    ("SILAC Arg+10 (13C6 15N4)", 10.0083),
    ("iTRAQ 4-plex tag (tagged vs untagged)", 144.1021),
    ("TMT tag (tagged vs untagged)", 229.1629),
    ("TMTpro or iTRAQ 8-plex tag (tagged vs untagged)", 304.2071),
]
# Pairs of heavy-label states (metabolic or chemical), as opposed to tagged vs untagged peptides
HEAVY_LABELS = {name for name, mass in LABEL_PAIRS if mass < 20}
HEAVY_MAJORITY = 0.75  # label-free sets show a heavy signature in at most about a third of their runs
HEAVY_MIN_RUNS = 3  # a signature in 2 of 2 runs is seen in labelled-tag and label-free sets alike
SDRF_HEAVY = re.compile(r"silac|dimethyl|\b(?:light|medium|heavy)\b|13c|15n|2h", re.I)
NOT_LABELS = {"isotope-like", "adduct-like"}
CAP = 10
RULES = (
    "Read from the raw files by PRIDE QC, without any identification search. Everything here is exploratory "
    "(the export marks it not for SDRF write-back): reporter-ion matches, the inferred acquisition method and "
    "precursor mass differences are hints, not observations of the sample design. Confirm each against the paper "
    "and the PRIDE record. Never write a label, channel, plex or modification value from these hints alone; use them "
    "to question a label, plex or acquisition method they contradict, and to spot runs that belong to another arm "
    "of the design (label vs label free, DDA vs DIA, a different reagent set)."
)
ADVISORY = (
    "Advisory: exploratory raw-file evidence (reporter ions and acquisition method inferred by PRIDE QC without "
    "identification). These notes never fail the review on their own; ask for a change only when the paper or the "
    "PRIDE record confirms it."
)


def _load(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def _value(metrics, prefix):
    for m in metrics or []:
        if isinstance(m, dict) and str(m.get("name", "")).startswith(prefix) and isinstance(m.get("value"), dict):
            return m["value"]
    return {}


def _acq_name(value):
    term = value.get("cv_term") if isinstance(value, dict) else None
    return (term or {}).get("name") if isinstance(term, dict) else None


def _reporter(metrics):
    """{method: {evaluated, positive, profile, channels}} summed over MS levels and over the centroid and profile
    metrics (they count disjoint spectra); None when the run has neither metric."""
    out = {}
    found = False
    for name, count, profile in ((CENTROID, "centroid_spectra", False), (PROFILE, "profile_spectra_evaluable", True)):
        value = _value(metrics, name)
        if not value:
            continue
        found = True
        for level in (value.get("levels") or {}).values():
            if not isinstance(level, dict):
                continue
            n = level.get(count) or 0
            for method, m in (level.get("methods") or {}).items():
                if not isinstance(m, dict):
                    continue
                acc = out.setdefault(method, {"evaluated": 0, "positive": 0, "profile": False, "channels": {}})
                acc["evaluated"] += n
                acc["positive"] += m.get("reporter_positive_spectra") or 0
                acc["profile"] = acc["profile"] or (profile and n > 0)
                for c in m.get("channels") or []:
                    if isinstance(c, dict) and c.get("channel") is not None:
                        ch = str(c["channel"])
                        acc["channels"][ch] = acc["channels"].get(ch, 0) + (c.get("spectra_with_hit") or 0)
    return out if found else None


def _shifts(metrics):
    """The high-support mass shifts of a run, with their first candidate only."""
    out = []
    for m in metrics or []:
        if not (isinstance(m, dict) and m.get("name") == SHIFTS and isinstance(m.get("value"), list)):
            continue
        for s in m["value"]:
            if not isinstance(s, dict) or s.get("confidence") != "high-support" or not isinstance(s.get("delta_mass_da"), (int, float)):
                continue
            cands = [u for u in s.get("unimod_candidates") or [] if isinstance(u, dict)]
            art = s.get("artifact_candidate") if isinstance(s.get("artifact_candidate"), dict) else {}
            out.append({"delta": float(s["delta_mass_da"]), "support": s.get("unique_spectrum_support") or 0,
                        "classification": s.get("classification") or "",
                        "candidate": (cands[0].get("name") if cands else art.get("name")),
                        "residual": (cands[0].get("residual_da") if cands else None)})
    return out


def read_mzqc(path):
    """(acquisition, reporter, shifts) of one mzQC; None when it cannot be read."""
    doc = _load(path)
    if not isinstance(doc, dict):
        return None
    doc = doc.get("mzQC", doc)
    rqs = doc.get("runQualities") if isinstance(doc, dict) else None
    rq = rqs[0] if isinstance(rqs, list) and rqs and isinstance(rqs[0], dict) else doc
    metrics = rq.get("qualityMetrics") if isinstance(rq, dict) else None
    if not isinstance(metrics, list):
        return None
    return _acq_name(_value(metrics, ACQUISITION)), _reporter(metrics), _shifts(metrics)


def read_public(project_dir):
    """The project's runs with the design metrics of their mzQC; None without a readable project.json."""
    root = Path(project_dir)
    project = _load(root / "project.json")
    if not isinstance(project, dict):
        return None
    summary = project.get("summary") if isinstance(project.get("summary"), dict) else {}
    runs = []
    for r in project.get("runs") or []:
        if not isinstance(r, dict) or not r.get("sourceFile"):
            continue
        name = str(r["sourceFile"])
        regime = _value(r.get("metrics"), "suggested fragment search tolerance").get("resolution_regime")
        run = {"file": name, "acquisition": _acq_name(_value(r.get("metrics"), ACQUISITION)),
               "ms2_resolution": regime, "reporter": None, "shifts": []}
        mzqc = root / Path(str(r.get("mzqc") or name + ".mzQC")).name
        read = read_mzqc(mzqc) if mzqc.is_file() else None
        if read:
            acq, run["reporter"], run["shifts"] = read
            run["acquisition"] = run["acquisition"] or acq
            run["mzqc"] = True
        runs.append(run)
    failed = []
    for f in project.get("failedRuns") or []:
        if isinstance(f, dict):
            name = f.get("sourceFile") or f.get("file") or f.get("name")
            if name:
                failed.append((str(name), str(f.get("reason") or f.get("error") or "")[:80]))
        elif f:
            failed.append((str(f), ""))
    qc_runs = summary.get("qcRuns") if isinstance(summary.get("qcRuns"), int) else len(runs)
    return {"qc_runs": qc_runs, "runs": runs, "failed": failed,
            "acquisition_methods": summary.get("acquisitionMethods") or [],
            "ms2_resolutions": summary.get("ms2Resolutions") or []}


# ---- reading the evidence ---------------------------------------------------------------------------------

def _with_reporter(data):
    return [r for r in data["runs"] if r.get("reporter") and any(m["evaluated"] for m in r["reporter"].values())]


def _positive(method):
    return method["evaluated"] > 0 and method["positive"] / method["evaluated"] >= POSITIVE


def _run_positive(run):
    return any(_positive(m) for m in (run.get("reporter") or {}).values())


def reagent_sets(data):
    """Per reagent set with reporter-positive runs: runs positive / runs evaluated, the median positive fraction,
    the channels that carry signal and those that do not (summed over the positive runs), and the spectra kind."""
    out = {}
    runs = _with_reporter(data)
    methods = list(dict.fromkeys(m for r in runs for m in r["reporter"]))
    for method in methods:
        evaluated = [r for r in runs if r["reporter"].get(method, {}).get("evaluated")]
        pos = [r["reporter"][method] for r in evaluated if _positive(r["reporter"][method])]
        if not pos:
            continue
        hits = collections.Counter()
        for m in pos:
            hits.update(m["channels"])
        top = max(hits.values(), default=0)
        channels = list(pos[0]["channels"])
        signal = [c for c in channels if top and hits[c] >= SIGNAL * top]
        kinds = {"profile" if m["profile"] else "centroid" for m in pos}
        out[method] = {"positive": len(pos), "evaluated": len(evaluated),
                       "fraction": statistics.median(m["positive"] / m["evaluated"] for m in pos),
                       "signal": signal, "silent": [c for c in channels if c not in signal],
                       "spectra": "+".join(sorted(kinds, reverse=False))}
    return out


def label_signatures(data):
    """{signature: (mass, runs, median spectra)} for high-support shifts that match a label pair."""
    seen = collections.defaultdict(list)
    for r in data["runs"]:
        best = {}
        for s in r.get("shifts") or []:
            if s["classification"] in NOT_LABELS:
                continue
            name, mass = min(LABEL_PAIRS, key=lambda p: abs(p[1] - s["delta"]))
            if abs(mass - s["delta"]) <= LABEL_TOLERANCE:
                best[(name, mass)] = max(best.get((name, mass), 0), s["support"])
        for k, support in best.items():
            seen[k].append(support)
    return {name: (mass, len(v), statistics.median(v)) for (name, mass), v in seen.items()}


def other_shifts(data, labels, limit=6):
    """The commonest high-support shifts that are not isotope or adduct artefacts and not label signatures."""
    label_masses = [m for m, _, _ in labels.values()]
    groups = collections.defaultdict(lambda: {"runs": set(), "support": [], "candidate": collections.Counter(), "classification": collections.Counter()})
    for r in data["runs"]:
        for s in r.get("shifts") or []:
            if s["classification"] in NOT_LABELS or any(abs(s["delta"] - m) <= LABEL_TOLERANCE for m in label_masses):
                continue
            g = groups[round(s["delta"], 2)]
            g["runs"].add(r["file"])
            g["support"].append(s["support"])
            g["classification"][s["classification"]] += 1
            if s["candidate"]:
                g["candidate"][s["candidate"]] += 1
    ranked = sorted(groups.items(), key=lambda kv: (-len(kv[1]["runs"]), -statistics.median(kv[1]["support"])))
    return [(delta, (g["candidate"].most_common(1)[0][0] if g["candidate"] else "-"),
             g["classification"].most_common(1)[0][0], len(g["runs"]), statistics.median(g["support"]))
            for delta, g in ranked[:limit]]


def _runs(n):
    return f"{n} run" if n == 1 else f"{n} runs"


def _names(names):
    names = sorted(names)
    return ", ".join(names[:CAP]) + (f" and {len(names) - CAP} more" if len(names) > CAP else "")


def _cell(text, limit=60):
    text = str(text).replace("|", "/")
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _minorities(runs, key):
    """[(value, files)] for the values of key that are not the commonest one."""
    c = collections.Counter(key(r) for r in runs if key(r))
    if len(c) < 2:
        return []
    top = c.most_common(1)[0][0]
    return [(v, [r["file"] for r in runs if key(r) == v]) for v in c if v != top]


def _mostly_low_resolution(data):
    regimes = [r["ms2_resolution"] for r in data["runs"] if r.get("ms2_resolution")]
    if regimes:
        return sum(1 for x in regimes if x.startswith("low")) > len(regimes) / 2
    return any("low" in str(x).lower() for x in data["ms2_resolutions"]) and not any("high" in str(x).lower() for x in data["ms2_resolutions"])


LOW_RES = ("MS2 is low resolution in most runs: a 10 ppm reporter match is unreliable there, and reporter ions "
           "may have been measured in MS3 only, so the absence of reporter signal says little.")


# ---- the evidence sheet -----------------------------------------------------------------------------------

def sheet_markdown(data):
    if not data or not (data["runs"] or data["qc_runs"]):
        return ""
    runs = data["runs"]
    lines = ["## Experimental design hints from the raw files (PRIDE QC, exploratory)", "", RULES, ""]
    head = f"{_runs(data['qc_runs'])} with QC, {len(data['failed'])} failed"
    if data["failed"]:
        head += ": " + _names(f"{n} ({why})" if why else n for n, why in data["failed"])
    lines.append(head + ".")
    unread = [r for r in runs if not r.get("mzqc")]
    if unread:
        lines.append(f"{len(unread)} listed run{' has' if len(unread) == 1 else 's have'} no readable mzQC.")
    acq = collections.Counter(r["acquisition"] for r in runs if r.get("acquisition"))
    acq_text = ", ".join(f"{k} ({_runs(n)})" for k, n in acq.most_common()) or ", ".join(map(str, data["acquisition_methods"]))
    if acq_text:
        lines.append(f"- Acquisition method (inferred): {acq_text}")
    res = collections.Counter(r["ms2_resolution"] for r in runs if r.get("ms2_resolution"))
    res_text = ", ".join(f"{k} ({_runs(n)})" for k, n in res.most_common()) or ", ".join(map(str, data["ms2_resolutions"]))
    if res_text:
        lines.append(f"- MS2 resolution: {res_text}")

    with_rep = _with_reporter(data)
    if with_rep:
        pos = [r for r in with_rep if _run_positive(r)]
        lines += ["", "### Isobaric reporter ions", ""]
        if pos:
            sets = reagent_sets(data)
            lines += [f"{len(pos)} of {len(with_rep)} runs with reporter evidence are reporter-positive (at least "
                      f"{POSITIVE:.0%} of spectra with 3 or more reporter channels) for one or more reagent sets. The sets "
                      "share reporter masses, so one kit lights up several rows: the channels with and without signal "
                      "show the plex and the unused channels (a 6-channel pattern on 127C and 129C rather than 127N and "
                      "129N can be an early TMT 6-plex kit).", "",
                      "| reagent set | runs positive | median positive fraction | spectra | channels with signal | channels without signal |",
                      "|---|---|---|---|---|---|"]
            for method, s in sets.items():
                lines.append(f"| {method} | {s['positive']}/{s['evaluated']} | {s['fraction']:.2f} | {s['spectra']} | "
                             f"{', '.join(s['signal']) or '-'} | {', '.join(s['silent']) or '-'} |")
        else:
            checked = ", ".join(dict.fromkeys(m for r in with_rep for m in r["reporter"]))
            lines.append(f"No reporter-ion signal in any of {len(with_rep)} runs with reporter evidence ({checked} "
                         "checked): evidence for a label-free or non-isobaric design, not proof.")
        if _mostly_low_resolution(data):
            lines.append(LOW_RES)

    labels = label_signatures(data)
    shifted = [r for r in runs if r.get("mzqc")]
    if labels:
        lines += ["", "### Isotopic-label signatures", "",
                  "High-support precursor mass differences that match the mass between two label states of one peptide "
                  "(SILAC, dimethyl, tag vs no tag). A signature in a minority of runs is typical of label-free data; one in "
                  "most runs, with high support, suggests labelling.", "",
                  "| signature | delta (Da) | runs | median spectra |", "|---|---|---|---|"]
        for name, (mass, n, support) in sorted(labels.items(), key=lambda kv: -kv[1][1]):
            lines.append(f"| {name} | {mass:.4f} | {n}/{len(shifted)} | {support:.0f} |")
    others = other_shifts(data, labels)
    if others:
        lines += ["", "### Other recurrent mass shifts", "",
                  "High-support shifts, mostly sample preparation and artefacts (isotope-selection and adduct shifts left out); "
                  "the candidate is mass-compatible only.", "",
                  "| delta (Da) | candidate | classification | runs | median spectra |", "|---|---|---|---|---|"]
        for delta, cand, cls, n, support in others:
            lines.append(f"| {delta:.2f} | {_cell(cand)} | {cls} | {n}/{len(shifted)} | {support:.0f} |")

    diverge = []
    for value, files in _minorities(runs, lambda r: r.get("acquisition")):
        diverge.append(f"- {value}: {_names(files)} ({len(files)} of {len(runs)} runs)")
    for value, files in _minorities(runs, lambda r: r.get("ms2_resolution")):
        diverge.append(f"- MS2 {value}: {_names(files)} ({len(files)} of {len(runs)} runs)")
    if with_rep:
        pos = [r["file"] for r in with_rep if _run_positive(r)]
        neg = [r["file"] for r in with_rep if not _run_positive(r)]
        if pos and neg:
            if len(pos) >= len(neg):
                diverge.append(f"- no reporter-ion signal: {_names(neg)} ({len(neg)} of {len(with_rep)} runs)")
            else:
                diverge.append(f"- reporter-positive: {_names(pos)} ({len(pos)} of {len(with_rep)} runs)")
    if diverge:
        lines += ["", "### Runs that differ from the majority", "",
                  "These can mark design structure (a label-free arm, a DIA library, a different reagent set) or "
                  "simply failed acquisitions: check them against the paper.", ""] + diverge
    return "\n".join(lines).rstrip() + "\n"


# ---- the reviewer's advisory notes ------------------------------------------------------------------------

ISOBARIC = re.compile(r"(?:tmt\s*pro|tmt|itraq)\D{0,3}(\d{3})\s*([nc])?\b", re.I)


def _sdrf_labels(rows):
    h = [c.strip().lower() for c in rows[0]]
    cols = [i for i, c in enumerate(h) if c == "comment[label]"]
    return [_nt(r[i]) for r in rows[1:] for i in cols if i < len(r) and r[i].strip()]


def _channel(label):
    m = ISOBARIC.search(label)
    return (m.group(1) + (m.group(2) or "").upper()) if m else None


def _has_signal(channel, signal):
    if channel in signal:
        return True
    return channel.isdigit() and (channel + "N" in signal or channel + "C" in signal)


def _sdrf_runs(rows, data):
    """The project's runs restricted to the files the SDRF lists (a project can have several SDRFs), and whether
    that was possible: with no SDRF file among the runs, all runs and False."""
    h = [c.strip().lower() for c in rows[0]]
    if "comment[data file]" not in h:
        return data, False
    i = h.index("comment[data file]")
    files = {_key(r[i]) for r in rows[1:] if i < len(r) and r[i].strip()}
    runs = [r for r in data["runs"] if _key(r["file"]) in files]
    if not runs:
        return data, False
    return dict(data, runs=runs, qc_runs=len(runs)), True


def compare(sdrf_path, data):
    """Advisory notes where the SDRF's label or acquisition method disagrees with strong raw-file evidence."""
    return compare_scoped(sdrf_path, data)[0]


def compare_scoped(sdrf_path, data):
    """(notes, scoped): the notes judge only the runs of the SDRF's data files; scoped is False when none of
    them has QC and the whole project was judged instead."""
    if not data:
        return [], False
    with open(sdrf_path, newline="", encoding="utf-8-sig", errors="replace") as fh:
        rows = list(csv.reader(fh, delimiter="\t"))
    if not rows:
        return [], False
    data, scoped = _sdrf_runs(rows, data)
    notes = []
    labels = _sdrf_labels(rows)
    channels = list(dict.fromkeys(c for c in map(_channel, labels) if c))
    with_rep = _with_reporter(data)
    pos = [r for r in with_rep if _run_positive(r)]
    sets = reagent_sets(data)
    if labels and all("label free" in x.lower() for x in labels) and with_rep and len(pos) > len(with_rep) / 2:
        best = max(sets.items(), key=lambda kv: (kv[1]["positive"], kv[1]["fraction"]))
        notes.append(f"comment[label] is label free, but {len(pos)} of {len(with_rep)} runs with reporter evidence are "
                     f"reporter-positive ({best[0]}: median {best[1]['fraction']:.0%} of spectra; channels with signal "
                     f"{', '.join(best[1]['signal'])}): check whether the samples were isobarically labelled.")
    if channels and with_rep:
        if not pos:
            # low-resolution MS2 is usually an MS3/SPS design whose reporters the 10 ppm match does not see
            if not _mostly_low_resolution(data):
                notes.append(f"comment[label] has {len(channels)} isobaric channels, but there is no reporter-ion signal in "
                             f"any of {len(with_rep)} runs with reporter evidence (high-resolution MS2): check the label.")
        else:
            signal = {c for s in sets.values() for c in s["signal"]}
            silent = [c for c in channels if not _has_signal(c, signal)]
            if silent:
                notes.append(f"SDRF channels with no reporter signal in any run: {', '.join(silent)}: check the plex and "
                             "the channel of each sample.")
            most = max(len(s["signal"]) for s in sets.values())
            if len(channels) > most:
                notes.append(f"comment[label] uses {len(channels)} channels, but at most {most} reporter channels carry "
                             "signal in any reagent set: check the plex.")
    notes += _heavy_label_notes(labels, data)
    h = [c.strip().lower() for c in rows[0]]
    if "comment[data file]" in h and "comment[proteomics data acquisition method]" in h:
        i_file, i_acq = h.index("comment[data file]"), h.index("comment[proteomics data acquisition method]")
        qc = {_key(r["file"]): r for r in data["runs"] if r.get("acquisition")}
        groups = collections.defaultdict(list)
        for row in rows[1:]:
            if max(i_file, i_acq) >= len(row):
                continue
            run = qc.get(_key(row[i_file]))
            sdrf_kind, qc_kind = _acq_kind(row[i_acq]), _acq_kind(run["acquisition"]) if run else None
            if run and sdrf_kind and qc_kind and sdrf_kind != qc_kind and run["file"] not in groups[(row[i_acq], run["acquisition"])]:
                groups[(row[i_acq], run["acquisition"])].append(run["file"])
        for (sdrf_value, qc_value), files in groups.items():
            notes.append(f"comment[proteomics data acquisition method] is {_nt(sdrf_value)}, but the raw files suggest "
                         f"{qc_value} (inferred) for {len(files)} file{'s' if len(files) > 1 else ''}: {_names(files)}.")
    return notes, scoped


def _heavy_label_notes(labels, data):
    """A heavy-label signature in most (and at least 3) runs of an SDRF without a SILAC or dimethyl label. The
    reverse (SILAC labels, no signature) is not noted: the shift search misses too many real SILAC designs."""
    shifted = len([r for r in data["runs"] if r.get("mzqc")])
    heavy = {k: v for k, v in label_signatures(data).items() if k in HEAVY_LABELS}
    sdrf_heavy = any(SDRF_HEAVY.search(x) for x in labels)
    if not labels or not shifted:
        return []
    if not sdrf_heavy:
        strong = [(k, v) for k, v in heavy.items() if v[1] >= HEAVY_MIN_RUNS and v[1] >= HEAVY_MAJORITY * shifted]
        if strong:
            name, (mass, n, support) = max(strong, key=lambda kv: (kv[1][1], kv[1][2]))
            return [f"comment[label] has no SILAC or dimethyl label, but the isotopic-label signature {name} "
                    f"({mass:.4f} Da) is in {n}/{shifted} runs with QC (median {support:.0f} spectra): this suggests "
                    "metabolic or chemical isotopic labelling; check the paper."]
    return []


def checks_markdown(sdrf_path, data):
    if not data:
        return ""
    try:
        notes, scoped = compare_scoped(sdrf_path, data)
    except (OSError, IndexError, csv.Error):
        return ""
    lines = ["## Raw-file design hints against the SDRF (PRIDE QC, advisory)", "", ADVISORY, ""]
    if not scoped:
        # The project's other runs may belong to another SDRF of the same project, so they are not judged
        lines += ["None of the SDRF's data files has QC in the export: no note (the project's other runs may belong to another SDRF)."]
        return "\n".join(lines) + "\n"
    lines += [f"- {n}" for n in notes] or ["No advisory note: the SDRF's label and acquisition method agree with the raw-file hints."]
    return "\n".join(lines) + "\n"


def main(argv):
    try:
        if argv[:1] == ["sheet"] and len(argv) >= 2:
            sys.stdout.write(sheet_markdown(read_public(argv[1])))
        elif argv[:1] == ["compare"] and len(argv) >= 3:
            sys.stdout.write(checks_markdown(argv[2], read_public(argv[1])))
        else:
            sys.stderr.write(__doc__)
    except Exception as e:  # never fail the task
        sys.stderr.write(f"sdrf_qc_design.py: {type(e).__name__}: {e}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
