import gzip

import sdrf_results as r


def test_reporter_intensity_columns_give_tmt_and_the_plex_size():
    cols = ["Protein IDs"] + [f"Reporter intensity {i}" for i in range(1, 11)] + [f"Reporter intensity corrected {i}" for i in range(1, 11)]
    assert r.table_labels(cols) == {"tmt": 10}


def test_four_or_eight_reporters_are_itraq():
    assert r.table_labels([f"Reporter intensity {i}" for i in range(1, 9)]) == {"itraq": 8}
    assert r.table_labels([f"Reporter intensity {i}" for i in range(1, 5)]) == {"itraq": 4}


def test_light_and_heavy_intensity_columns_are_silac():
    assert r.table_labels(["Protein IDs", "Intensity", "Intensity L", "Intensity H", "Ratio H/L"]) == {"silac": 2}
    assert r.table_labels(["Intensity L", "Intensity M", "Intensity H"]) == {"silac": 3}


def test_a_plain_label_free_table_gives_nothing():
    assert r.table_labels(["Protein IDs", "Intensity", "LFQ intensity A", "iBAQ"]) == {}


def test_per_sample_intensity_columns_are_not_silac():
    assert r.table_labels(["Intensity A1", "Intensity L-1", "Intensity High"]) == {}


def test_evidence_labeling_state_above_zero_is_silac():
    head = "Sequence\tLabeling State\tRaw file"
    assert r.evidence_labels(head + "\nAAK\t0\ta\nCCR\t1\ta\n") == {"silac": 2}
    assert r.evidence_labels(head + "\nAAK\t0\ta\nCCR\t0\ta\n") == {}


def test_mztab_quantification_reagents_name_the_label():
    t = ("MTD\tmzTab-version\t1.0.0\nMTD\tassay[1]-quantification_reagent\t[PRIDE, PRIDE:0000114, iTRAQ reagent 114, ]\n"
         "MTD\tassay[2]-quantification_reagent\t[PRIDE, PRIDE:0000115, iTRAQ reagent 115, ]\nPRH\tx\n")
    assert r.mztab_labels(t) == {"itraq": 2}
    free = "MTD\tassay[1]-quantification_reagent\t[MS, MS:1002038, unlabeled sample, ]\n"
    assert r.mztab_labels(free) == {}


def test_fragpipe_workflow_with_tmt_integrator_is_tmt():
    assert r.workflow_labels("tmtintegrator.run-tmtintegrator=true\ntmtintegrator.channel_num=TMT-11\n") == {"tmt": 11}
    assert r.workflow_labels("tmtintegrator.run-tmtintegrator=false\n") == {}


def test_read_by_name_picks_the_parser(tmp_path):
    assert r.labels_of("proteinGroups.txt", b"Protein IDs\tReporter intensity 1\tReporter intensity 2\n") == {"tmt": 2}
    assert r.labels_of("x.mztab", b"MTD\tassay[1]-quantification_reagent\t[a, b, TMT reagent 126, ]\n") == {"tmt": 1}
    assert r.labels_of("other.txt", b"a\tb\n") is None


def test_gzipped_head_is_read_even_when_cut_mid_stream():
    raw = gzip.compress(b"Protein IDs\tIntensity L\tIntensity H\n" + b"P1\t1\t2\n" * 20000)
    assert r.labels_of("proteinGroups.txt.gz", raw[: len(raw) // 2]) == {"silac": 2}
