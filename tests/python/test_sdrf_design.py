import sdrf_design

HEAD = ("source name\tcharacteristics[organism]\tcharacteristics[treatment]\tcharacteristics[enrichment process]\t"
        "characteristics[biological replicate]\tcomment[data file]\tfactor value[treatment]\n")


def sdrf(tmp_path, rows, head=HEAD):
    p = tmp_path / "PXD1.sdrf.tsv"
    p.write_text(head + "".join("\t".join(r) + "\n" for r in rows))
    return p


def kinds(found):
    return [k for k, _ in found]


def test_file_name_words_that_split_the_runs_but_appear_in_no_column_are_flagged(tmp_path):
    rows = [(f"s{i}", "Homo sapiens", t, "not applicable", "1", f, t)
            for i, (t, f) in enumerate([("dimethyl sulfoxide", "DMSOinput.raw"), ("dimethyl sulfoxide", "DMSOelute.raw"),
                                        ("NSC697923", "NSCinput.raw"), ("NSC697923", "NSCelute.raw")])]
    found = sdrf_design.problems(sdrf(tmp_path, rows))
    assert kinds(found) == ["cue"]
    assert "input" in found[0][1] and "elute" in found[0][1]


def test_cue_that_a_column_encodes_is_not_flagged(tmp_path):
    rows = [(f"s{i}", "Homo sapiens", t, e, "1", f, t)
            for i, (t, e, f) in enumerate([("vehicle", "input", "veh_input.raw"), ("vehicle", "elute", "veh_elute.raw"),
                                           ("drug", "input", "drug_input.raw"), ("drug", "elute", "drug_elute.raw")])]
    assert sdrf_design.problems(sdrf(tmp_path, rows)) == []


def test_an_abbreviation_is_encoded_when_a_column_groups_the_runs_the_same_way(tmp_path):
    rows = [(f"s{i}", "Homo sapiens", t, "not applicable", "1", f, t)
            for i, (t, f) in enumerate([("dimethyl sulfoxide", "DMSO_1.raw"), ("dimethyl sulfoxide", "DMSO_2.raw"),
                                        ("NSC697923", "NSC_1.raw"), ("NSC697923", "NSC_2.raw")])]
    assert sdrf_design.problems(sdrf(tmp_path, rows)) == []


def test_a_word_in_one_file_only_is_not_a_cue(tmp_path):
    rows = [(f"s{i}", "Homo sapiens", "x", "n", "1", f, "x")
            for i, f in enumerate(["a_run1.raw", "a_run2.raw", "a_rerun.raw", "a_run3.raw"])]
    assert "cue" not in kinds(sdrf_design.problems(sdrf(tmp_path, rows)))


def test_dates_numbers_and_instrument_words_are_not_cues(tmp_path):
    rows = [(f"s{i}", "Homo sapiens", "x", "n", "1", f, "x")
            for i, f in enumerate(["20180420_ESTM-07_w500fmol.raw", "20180420_ESTM-08_w500fmol.raw",
                                   "20180515_ESTM-13_w500fmol.raw", "20180515_ESTM-14_w500fmol.raw"])]
    assert "cue" not in kinds(sdrf_design.problems(sdrf(tmp_path, rows)))


def test_factor_that_repeats_the_source_name_is_flagged(tmp_path):
    rows = [(f"sample {i}", "Homo sapiens", "x", "n", "1", f"f{i}.raw", f"sample {i}") for i in range(1, 7)]
    assert "id_factor" in kinds(sdrf_design.problems(sdrf(tmp_path, rows)))


def test_factor_named_for_the_sample_with_unique_values_is_flagged(tmp_path):
    head = HEAD.replace("factor value[treatment]", "factor value[sample name]")
    rows = [(f"s{i}", "Homo sapiens", "x", "n", "1", f"f{i}.raw", f"L{i:03d}") for i in range(1, 7)]
    assert "id_factor" in kinds(sdrf_design.problems(sdrf(tmp_path, rows, head)))


def test_unique_values_of_a_real_variable_are_not_an_identifier(tmp_path):
    head = HEAD.replace("factor value[treatment]", "factor value[cell line]")
    rows = [(f"s{i}", "Homo sapiens", "x", "n", "1", f"f{i}.raw", c) for i, c in enumerate(["SK-UT-1", "SK-UT-1B", "HeLa", "A549"])]
    assert "id_factor" not in kinds(sdrf_design.problems(sdrf(tmp_path, rows, head)))


def test_factor_with_a_few_groups_is_not_an_identifier(tmp_path):
    rows = [(f"s{i}", "Homo sapiens", g, "n", "1", f"f{i}.raw", g) for i, g in enumerate(["a", "a", "b", "b", "c", "c"])]
    assert "id_factor" not in kinds(sdrf_design.problems(sdrf(tmp_path, rows)))


def test_mixed_sentinels_in_one_column_are_noted(tmp_path):
    rows = [("s1", "Homo sapiens", "x", "not applicable", "1", "a.raw", "x"), ("s2", "Homo sapiens", "x", "not available", "1", "b.raw", "x")]
    found = sdrf_design.problems(sdrf(tmp_path, rows))
    assert kinds(found) == ["sentinels"] and "enrichment process" in found[0][1]


def test_identical_rows_without_a_factor_are_noted_as_uniform(tmp_path):
    head = "source name\tcharacteristics[organism]\tcharacteristics[cell line]\tcomment[data file]\n"
    rows = [(f"s{i}", "Homo sapiens", "SW48", f"r{i}.raw") for i in range(1, 7)]
    found = sdrf_design.problems(sdrf(tmp_path, rows, head))
    assert kinds(found) == ["uniform"]


def test_two_runs_are_never_uniform(tmp_path):
    head = "source name\tcharacteristics[organism]\tcomment[data file]\n"
    assert sdrf_design.problems(sdrf(tmp_path, [("s1", "Homo sapiens", "a.raw"), ("s2", "Homo sapiens", "b.raw")], head)) == []


def test_section_blocks_on_cues_and_notes_the_rest(tmp_path):
    rows = [(f"s{i}", "Homo sapiens", t, "not applicable", "1", f, t)
            for i, (t, f) in enumerate([("a", "ctrlinput.raw"), ("a", "ctrleluate.raw"), ("b", "drugInput.raw"), ("b", "drugEluate.raw")])]
    text = sdrf_design.section(sdrf(tmp_path, rows))
    assert "BLOCKER" in text and "input" in text.lower()
    clean = sdrf_design.section(sdrf(tmp_path, [("s1", "Homo sapiens", "a", "n", "1", "a.raw", "a")]))
    assert "BLOCKER" not in clean and "No design" in clean


def test_a_file_without_a_data_file_column_is_not_checked(tmp_path):
    p = tmp_path / "PXD1.sdrf.tsv"
    p.write_text("source name\tcharacteristics[organism]\ns1\tHomo sapiens\n")
    assert sdrf_design.problems(p) == []


def test_a_cue_inside_one_group_of_a_column_is_encoded(tmp_path):
    rows = [(f"s{i}", "Homo sapiens", "x", e, "1", f, "x")
            for i, (e, f) in enumerate([("none", "a_input1.raw"), ("none", "a_input2.raw"),
                                        ("resin", "b_elute.raw"), ("resin", "c_elute.raw"),
                                        ("resin", "d_enriched.raw"), ("resin", "e_enriched.raw")])]
    assert sdrf_design.problems(sdrf(tmp_path, rows)) == []


def test_a_factor_that_is_not_available_on_every_row_is_hollow(tmp_path):
    rows = [(f"s{i}", "Homo sapiens", "not available", "n", "1", f"r{i}.raw", "not available") for i in range(1, 7)]
    found = sdrf_design.problems(sdrf(tmp_path, rows))
    assert "hollow" in kinds(found)
    assert "factor value[treatment]" in dict(found)["hollow"]


def test_a_hollow_factor_does_not_hide_identical_rows(tmp_path):
    rows = [(f"s{i}", "Homo sapiens", "not available", "n", "1", f"r{i}.raw", "not available") for i in range(1, 7)]
    assert "uniform" in kinds(sdrf_design.problems(sdrf(tmp_path, rows)))


def test_a_factor_with_some_unknown_rows_is_not_hollow(tmp_path):
    rows = [(f"s{i}", "Homo sapiens", t, "n", "1", f"r{i}.raw", t)
            for i, t in enumerate(["drug", "drug", "vehicle", "not available"])]
    assert "hollow" not in kinds(sdrf_design.problems(sdrf(tmp_path, rows)))


def test_a_hollow_factor_blocks_the_review(tmp_path):
    rows = [(f"s{i}", "Homo sapiens", "x", "n", "1", f"r{i}.raw", "not applicable") for i in range(1, 3)]
    assert "BLOCKER" in sdrf_design.section(sdrf(tmp_path, rows))


def test_a_hollow_factor_with_both_sentinels_is_described_truthfully(tmp_path):
    rows = [(f"s{i}", "Homo sapiens", "x", "n", "1", f"r{i}.raw", v)
            for i, v in enumerate(["not available", "not applicable", "not available", "not applicable"])]
    text = dict(sdrf_design.problems(sdrf(tmp_path, rows)))["hollow"]
    assert "not available or not applicable on every row" in text
