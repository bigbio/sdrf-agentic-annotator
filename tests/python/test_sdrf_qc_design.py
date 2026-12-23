import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "bin"))
import sdrf_qc_design as qd  # noqa: E402

DATA = Path(__file__).resolve().parents[1] / "data" / "qc_public"
TMT = DATA / "PXD000001"  # one TMT run, profile MS2: the centroid reporter metric skips every spectrum
LF = DATA / "PXD017499"  # label-free, fractionated, low-resolution MS2; 3 runs listed, 2 with mzQC


# ---- synthetic projects built from the shapes of the real export ----------------------------------------

def _channels(names, hits):
    return [{"channel": n, "spectra_with_hit": h} for n, h in zip(names, hits)]


TMT10 = ["126", "127N", "127C", "128N", "128C", "129N", "129C", "130N", "130C", "131"]


def _tmt_metric(name, level, scanned, positive, hits, profile=False):
    count = "profile_spectra_evaluable" if profile else "centroid_spectra"
    lv = {count: scanned, "methods": {"TMT10": {"reporter_positive_spectra": positive, "channels": _channels(TMT10, hits)}}}
    if not profile:
        lv["spectra_scanned"] = scanned
    return {"name": name, "value": {"scientific_status": "EXPLORATORY_NOT_FOR_AUTOMATIC_SDRF_WRITEBACK", "levels": {level: lv}}}


def _mzqc(path, label, acquisition="Data-dependent acquisition", tmt=None, shifts=None):
    qms = [{"name": "acquisition method inference evidence",
            "value": {"cv_term": {"name": acquisition}, "classification": "INFERRED_NOT_OBSERVED"}}]
    qms += tmt or []
    if shifts is not None:
        qms.append({"name": "putative modification mass shifts", "value": shifts})
    path.write_text(json.dumps({"mzQC": {"runQualities": [{"metadata": {"label": label}, "qualityMetrics": qms}]}}))


def _project(root, runs, failed=(), regime="high-resolution"):
    root.mkdir(parents=True, exist_ok=True)
    doc = {"summary": {"qcRuns": len(runs), "acquisitionMethods": sorted({a for _, a in runs}),
                       "ms2Resolutions": ["High resolution" if regime.startswith("high") else "Low resolution"]},
           "runs": [{"sourceFile": f, "mzqc": f + ".mzQC",
                     "metrics": [{"name": "acquisition method inference evidence", "value": {"cv_term": {"name": a}}},
                                 {"name": "suggested fragment search tolerance", "value": {"resolution_regime": regime}}]}
                    for f, a in runs],
           "failedRuns": list(failed)}
    (root / "project.json").write_text(json.dumps(doc))
    return root


def _tmt_run(scanned=1000, positive=800, hits=(700, 0, 650, 0, 640, 2, 600, 0, 610, 690)):
    return [_tmt_metric("TMT reporter-ion channel evidence", "MS2", scanned, positive, list(hits))]


def _sdrf(path, labels, files=None, acquisition="NT=Data-Dependent Acquisition;AC=PRIDE:0000627"):
    files = files or [f"run{i}.raw" for i in range(1, len(labels) + 1)]
    rows = [["source name", "comment[data file]", "comment[label]", "comment[proteomics data acquisition method]"]]
    rows += [[f"s{i}", f, lab, acquisition] for i, (f, lab) in enumerate(zip(files, labels))]
    with open(path, "w", newline="") as fh:
        csv.writer(fh, delimiter="\t", lineterminator="\n").writerows(rows)
    return path


# ---- reading -------------------------------------------------------------------------------------------

def test_reads_project_runs_and_summary():
    d = qd.read_public(LF)
    assert d["qc_runs"] == 24 and d["failed"] == []
    assert [r["file"] for r in d["runs"]] == ["SnRK_Rep1_Fraction1.raw", "SnRK_Rep1_Fraction2.raw", "SnRK_Rep1_Fraction3.raw"]
    assert d["runs"][0]["acquisition"] == "Data-dependent acquisition"
    assert d["runs"][0]["ms2_resolution"] == "low-resolution"
    assert d["runs"][2]["reporter"] is None  # no mzQC for the third run


def test_profile_spectra_skipped_by_the_centroid_metric_are_read_from_the_profile_metric():
    run = qd.read_public(TMT)["runs"][0]
    tmt6 = run["reporter"]["TMT6"]
    assert tmt6["evaluated"] == 5798 and tmt6["positive"] == 4435  # all from the profile metric
    assert tmt6["channels"]["131"] == 5050 and tmt6["channels"]["127"] == 1


def test_only_the_needed_mass_shifts_are_kept():
    run = qd.read_public(LF)["runs"][0]
    assert run["shifts"] and all(set(s) == {"delta", "support", "classification", "candidate", "residual"} for s in run["shifts"])
    assert all(s["support"] >= 0 for s in run["shifts"])


def test_missing_and_corrupt_files_never_fail(tmp_path):
    assert qd.read_public(tmp_path / "missing") is None
    (tmp_path / "p").mkdir()
    (tmp_path / "p" / "project.json").write_text("{not json")
    assert qd.read_public(tmp_path / "p") is None
    root = _project(tmp_path / "q", [("a.raw", "Data-dependent acquisition"), ("b.raw", "Data-dependent acquisition")])
    (root / "a.raw.mzQC").write_text("{broken")
    d = qd.read_public(root)
    assert [r["reporter"] for r in d["runs"]] == [None, None]
    assert qd.sheet_markdown(d)  # still renders the run summary
    assert qd.main(["sheet", str(tmp_path / "missing")]) == 0
    assert qd.main(["compare", str(root), str(tmp_path / "missing.sdrf.tsv")]) == 0


# ---- the evidence sheet ---------------------------------------------------------------------------------

def test_sheet_for_tmt_project_shows_reporter_channels_and_tag_shift():
    md = qd.sheet_markdown(qd.read_public(TMT))
    assert md.startswith("## Experimental design hints from the raw files (PRIDE QC, exploratory)")
    assert "never write" in md.lower()
    assert "1 of 1 runs" in md
    assert "| TMT10 | 1/1 |" in md
    assert "126, 127C, 128C, 129C, 130C, 131" in md  # the six channels that carry signal
    assert "127N, 128N, 129N, 130N" in md  # unused TMT10 channels
    assert "TMT tag" in md  # 229.16 Da shift between tagged and untagged precursors


def test_sheet_for_label_free_project_says_no_reporter_ions_as_evidence_not_proof():
    md = qd.sheet_markdown(qd.read_public(LF))
    assert "No reporter-ion signal" in md and "not proof" in md
    assert "low resolution" in md.lower()  # reporter matching is weak on low-resolution MS2
    assert "Isotopic-label" not in md  # nothing in these runs looks like a label pair
    assert "24 runs with QC" in md and "1 listed run has no readable mzQC" in md


def test_mixed_runs_are_listed_by_file_name(tmp_path):
    runs = [(f"tmt_{i}.raw", "Data-dependent acquisition") for i in range(4)] + [("lf_1.raw", "Data-dependent acquisition"), ("dia_1.raw", "Data-independent acquisition")]
    root = _project(tmp_path / "mix", runs, failed=[{"sourceFile": "bad.raw", "reason": "conversion failed"}])
    for f, a in runs:
        tmt = _tmt_run() if f.startswith("tmt") else _tmt_run(positive=0, hits=(3,) * 10)
        _mzqc(root / (f + ".mzQC"), f, a, tmt=tmt, shifts=[])
    md = qd.sheet_markdown(qd.read_public(root))
    assert "Runs that differ from the majority" in md
    assert "dia_1.raw" in md and "Data-independent acquisition" in md
    assert "no reporter-ion signal: dia_1.raw, lf_1.raw" in md
    assert "1 failed" in md and "bad.raw" in md


def test_profile_only_tmt(tmp_path):
    root = _project(tmp_path / "prof", [("p.raw", "Data-dependent acquisition")])
    hits = [900, 880, 0, 870, 0, 860, 0, 850, 0, 840]
    tmt = [_tmt_metric("TMT reporter-ion channel evidence", "MS2", 0, 0, [0] * 10),
           _tmt_metric("TMT experimental profile reporter-ion evidence", "MS2", 1000, 900, hits, profile=True)]
    _mzqc(root / "p.raw.mzQC", "p.raw", tmt=tmt, shifts=[])
    d = qd.read_public(root)
    assert d["runs"][0]["reporter"]["TMT10"] == {"evaluated": 1000, "positive": 900, "profile": True,
                                                  "channels": dict(zip(TMT10, hits))}
    md = qd.sheet_markdown(d)
    assert "| TMT10 | 1/1 |" in md and "profile" in md


def test_isotopic_label_pairs_are_separate_from_artifacts(tmp_path):
    shifts = [{"delta_mass_da": 8.0141, "unique_spectrum_support": 900, "classification": "putative-modification", "confidence": "high-support",
               "unimod_candidates": [{"name": "Label:13C(6)15N(2)", "source_classification": "Isotopic label", "residual_da": 0.0001}]},
              {"delta_mass_da": 10.0084, "unique_spectrum_support": 700, "classification": "putative-modification", "confidence": "high-support",
               "unimod_candidates": []},
              {"delta_mass_da": 6.012, "unique_spectrum_support": 50, "classification": "sample-prep-modification", "confidence": "moderate-support",
               "unimod_candidates": []},  # weak: not a label
              {"delta_mass_da": 1.0034, "unique_spectrum_support": 5000, "classification": "isotope-like", "confidence": "high-support",
               "artifact_candidate": {"name": "C13 isotope-selection shift x1"}, "unimod_candidates": []},
              {"delta_mass_da": 15.9949, "unique_spectrum_support": 400, "classification": "putative-ptm", "confidence": "high-support",
               "unimod_candidates": [{"name": "Oxidation or Hydroxylation", "source_classification": "Post-translational", "residual_da": 0.0005}]}]
    root = _project(tmp_path / "silac", [("s1.raw", "Data-dependent acquisition"), ("s2.raw", "Data-dependent acquisition")])
    for f in ("s1.raw", "s2.raw"):
        _mzqc(root / (f + ".mzQC"), f, tmt=_tmt_run(positive=0, hits=(0,) * 10), shifts=shifts)
    md = qd.sheet_markdown(qd.read_public(root))
    iso, _, rest = md.partition("Isotopic-label")[2].partition("Other recurrent")
    assert "SILAC Lys+8" in iso and "SILAC Arg+10" in iso and "6.01" not in iso
    assert "Oxidation or Hydroxylation" in rest and "Oxidation" not in iso
    assert "1.00" not in md.partition("Other recurrent")[2]  # isotope-selection shifts are not listed


def test_long_lists_are_capped(tmp_path):
    runs = [(f"r{i:03d}.raw", "Data-dependent acquisition") for i in range(60)] + [(f"d{i:03d}.raw", "Data-independent acquisition") for i in range(25)]
    root = _project(tmp_path / "big", runs)
    md = qd.sheet_markdown(qd.read_public(root))
    assert "and 15 more" in md
    assert len(md) < 6000


def test_empty_input_gives_no_section():
    assert qd.sheet_markdown(None) == ""
    assert qd.checks_markdown("x.tsv", None) == ""


# ---- the reviewer's advisory notes ----------------------------------------------------------------------

def _tmt_project(tmp_path, n=4, hits=(700, 0, 650, 0, 640, 2, 600, 0, 610, 690)):
    runs = [(f"run{i}.raw", "Data-dependent acquisition") for i in range(1, n + 1)]
    root = _project(tmp_path / "t", runs)
    for f, _ in runs:
        _mzqc(root / (f + ".mzQC"), f, tmt=_tmt_run(hits=hits), shifts=[])
    return qd.read_public(root)


def test_label_free_sdrf_with_tmt_positive_runs_gets_an_advisory_note(tmp_path):
    d = _tmt_project(tmp_path)
    sdrf = _sdrf(tmp_path / "x.sdrf.tsv", ["NT=label free sample;AC=MS:1002038"] * 4)
    notes = qd.compare(sdrf, d)
    assert any("label free" in n and "4 of 4" in n for n in notes)
    md = qd.checks_markdown(sdrf, d)
    assert "advisory" in md.lower() and "never fail" in md.lower()


def test_sdrf_channels_without_reporter_signal_are_noted(tmp_path):
    d = _tmt_project(tmp_path)
    labels = [f"NT=TMT{c};AC=MS:1002616" for c in TMT10]  # a 10-plex; only 6 channels carry signal
    sdrf = _sdrf(tmp_path / "x.sdrf.tsv", labels, files=["run1.raw"] * 10)
    notes = qd.compare(sdrf, d)
    assert any("127N, 128N, 129N, 130N" in n for n in notes)
    assert any("10 channels" in n and "6" in n for n in notes)


def test_matching_tmt_sdrf_gets_no_note(tmp_path):
    d = _tmt_project(tmp_path)
    labels = [f"NT=TMT{c};AC=MS:1002616" for c in ("126", "127C", "128C", "129C", "130C", "131")]
    assert qd.compare(_sdrf(tmp_path / "x.sdrf.tsv", labels, files=["run1.raw"] * 6), d) == []


def test_tmt_sdrf_without_reporter_ions_on_low_resolution_ms2_gets_no_note(tmp_path):
    # MS3/SPS designs read reporters in MS3 at high resolution and fragment in a low-resolution ion trap
    root = _project(tmp_path / "ms3", [("run1.raw", "Data-dependent acquisition")], regime="low-resolution")
    _mzqc(root / "run1.raw.mzQC", "run1.raw", tmt=_tmt_run(positive=0, hits=(1,) * 10), shifts=[])
    sdrf = _sdrf(tmp_path / "x.sdrf.tsv", ["NT=TMT126;AC=MS:1002616", "NT=TMT127N;AC=MS:1002616"], files=["run1.raw"] * 2)
    assert qd.compare(sdrf, qd.read_public(root)) == []


def test_two_sdrf_project_judges_only_the_runs_of_each_sdrf(tmp_path):
    # PXD077510: a label-free liver SDRF next to a TMTpro16 SDRF in the same project
    runs = [(f"tmt_{i}.raw", "Data-dependent acquisition") for i in range(4)] + [(f"liver_{i}.raw", "Data-dependent acquisition") for i in range(2)]
    root = _project(tmp_path / "two", runs)
    for f, _ in runs:
        _mzqc(root / (f + ".mzQC"), f, tmt=_tmt_run() if f.startswith("tmt") else _tmt_run(positive=0, hits=(2,) * 10), shifts=[])
    d = qd.read_public(root)
    liver = _sdrf(tmp_path / "liver.sdrf.tsv", [LF_LABEL] * 2, files=["LIVER_0.mzML", "liver_1"])  # other extension, case, none
    assert qd.compare(liver, d) == []
    tmt = _sdrf(tmp_path / "tmt.sdrf.tsv", [LF_LABEL] * 4, files=[f"tmt_{i}.raw" for i in range(4)])
    assert any("4 of 4" in n for n in qd.compare(tmt, d))
    assert "judge all runs" not in qd.checks_markdown(liver, d)


def test_sdrf_without_files_in_the_export_gets_no_notes(tmp_path):
    # the other runs of the project may belong to another SDRF (PXD077510: label-free liver next to TMTpro16 heart)
    d = _tmt_project(tmp_path)
    sdrf = _sdrf(tmp_path / "x.sdrf.tsv", [LF_LABEL] * 2, files=["other1.raw", "other2.raw"])
    md = qd.checks_markdown(sdrf, d)
    assert "None of the SDRF's data files has QC" in md and "4 of 4" not in md and "\n- " not in md


def test_tmt_sdrf_without_reporter_ions_is_noted(tmp_path):
    root = _project(tmp_path / "n", [("run1.raw", "Data-dependent acquisition")])
    _mzqc(root / "run1.raw.mzQC", "run1.raw", tmt=_tmt_run(positive=0, hits=(1,) * 10), shifts=[])
    sdrf = _sdrf(tmp_path / "x.sdrf.tsv", ["NT=TMT126;AC=MS:1002616", "NT=TMT127N;AC=MS:1002616"], files=["run1.raw"] * 2)
    assert any("no reporter-ion signal" in n for n in qd.compare(sdrf, qd.read_public(root)))


def test_acquisition_method_contradiction_is_noted(tmp_path):
    root = _project(tmp_path / "a", [("run1.raw", "Data-independent acquisition")])
    sdrf = _sdrf(tmp_path / "x.sdrf.tsv", ["NT=label free sample;AC=MS:1002038"])
    notes = qd.compare(sdrf, qd.read_public(root))
    assert any("Data-independent acquisition" in n and "run1.raw" in n for n in notes)


def test_label_free_fixture_and_label_free_sdrf_agree(tmp_path):
    files = ["SnRK_Rep1_Fraction1.raw", "SnRK_Rep1_Fraction2.raw"]
    sdrf = _sdrf(tmp_path / "x.sdrf.tsv", ["NT=label free sample;AC=MS:1002038"] * 2, files=files)
    assert qd.compare(sdrf, qd.read_public(LF)) == []
    assert "No advisory note" in qd.checks_markdown(sdrf, qd.read_public(LF))


# ---- isotopic-label signatures against the SDRF label ------------------------------------------------------
# Fractions of runs with a heavy-label signature seen in the real export: true SILAC sets 3/3 to 12/12
# (PXD073558 3/4), label-free sets at most 35/149, 7/20, 6/37, 5/15 and 1/2.

def _shift(delta, support):
    return {"delta_mass_da": delta, "unique_spectrum_support": support, "classification": "putative-modification",
            "confidence": "high-support", "unimod_candidates": []}


def _silac_project(tmp_path, n_runs, n_with, delta=6.0201, support=6613):
    runs = [(f"run{i}.raw", "Data-dependent acquisition") for i in range(1, n_runs + 1)]
    root = _project(tmp_path / f"s{n_runs}_{n_with}", runs)
    for i, (f, _) in enumerate(runs):
        _mzqc(root / (f + ".mzQC"), f, tmt=_tmt_run(positive=0, hits=(0,) * 10),
              shifts=[_shift(delta, support)] if i < n_with else [])
    return qd.read_public(root)


LF_LABEL = "NT=label free sample;AC=MS:1002038"


def _label_notes(tmp_path, data, label):
    files = [r["file"] for r in data["runs"]]  # the SDRF lists every run of the project
    return [x for x in qd.compare(_sdrf(tmp_path / "x.sdrf.tsv", [label] * len(files), files=files), data) if "isotopic" in x]


def test_label_free_sdrf_with_silac_signature_in_most_runs_gets_a_note(tmp_path):
    notes = _label_notes(tmp_path, _silac_project(tmp_path, 3, 3), LF_LABEL)  # PXD074293: Arg+6 in 3/3
    assert len(notes) == 1 and "SILAC Arg+6" in notes[0] and "3/3" in notes[0] and "6613" in notes[0]


def test_signature_in_three_of_four_runs_is_enough(tmp_path):
    assert _label_notes(tmp_path, _silac_project(tmp_path, 4, 3, delta=8.0142, support=751), LF_LABEL)


def test_signature_in_a_minority_of_runs_is_label_free_noise(tmp_path):
    for n_runs, n_with in ((149, 35), (20, 7), (15, 5), (2, 1)):
        assert not _label_notes(tmp_path, _silac_project(tmp_path, n_runs, n_with, support=138), LF_LABEL)


def test_signature_needs_at_least_three_runs(tmp_path):
    assert not _label_notes(tmp_path, _silac_project(tmp_path, 1, 1), LF_LABEL)
    # PXD060976, a TMTpro16 SDRF: Arg+6 in 2/2 runs, median 562 spectra
    tmt = "NT=TMTpro126;AC=MS:1003352"
    assert not _label_notes(tmp_path, _silac_project(tmp_path, 2, 2, support=562), tmt)
    assert _label_notes(tmp_path, _silac_project(tmp_path, 3, 3), LF_LABEL)


def test_tag_signature_does_not_suggest_isotopic_labelling(tmp_path):
    assert not _label_notes(tmp_path, _silac_project(tmp_path, 3, 3, delta=229.1629), LF_LABEL)


def test_silac_sdrf_with_its_signature_gets_no_note(tmp_path):
    assert not _label_notes(tmp_path, _silac_project(tmp_path, 3, 3), "NT=SILAC heavy;AC=MS:1002038")


def test_silac_sdrf_without_any_signature_gets_no_note(tmp_path):
    # real SILAC designs (DIA-SILAC, dynamic SILAC) often show no signature
    data = _silac_project(tmp_path, 128, 0)
    assert not _label_notes(tmp_path, data, "NT=SILAC heavy;AC=MS:1002038")
    md = qd.checks_markdown(_sdrf(tmp_path / "y.sdrf.tsv", ["NT=SILAC heavy;AC=MS:1002038"] * 3), data)
    assert "No advisory note" in md


def test_sheet_explains_minority_versus_majority_signatures(tmp_path):
    md = qd.sheet_markdown(_silac_project(tmp_path, 3, 3))
    assert "minority of runs is typical of label-free data" in md
