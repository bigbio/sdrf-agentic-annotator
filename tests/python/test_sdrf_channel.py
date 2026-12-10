import sdrf_channel

HEAD = "source name\tcomment[label]\tcomment[data file]\n"


def sdrf(tmp_path, rows):
    p = tmp_path / "PXD1.sdrf.tsv"
    p.write_text(HEAD + "".join("\t".join(r) + "\n" for r in rows))
    return p


def test_file_named_light_but_labelled_heavy_is_a_mismatch(tmp_path):
    p = sdrf(tmp_path, [("a", "SILAC heavy", "WT_SILAC_light192R.raw"), ("b", "SILAC light", "KO_SILAC_heavy.raw")])
    kinds = [k for k, _ in sdrf_channel.problems(p)]
    assert kinds == ["file name"]


def test_file_name_that_agrees_with_the_label_is_clean(tmp_path):
    p = sdrf(tmp_path, [("a", "SILAC light", "WT_light.raw"), ("b", "SILAC heavy", "KO_heavy.raw")])
    assert sdrf_channel.problems(p) == []


def test_a_file_with_one_row_per_channel_is_not_judged_by_its_name(tmp_path):
    p = sdrf(tmp_path, [("a", "SILAC light", "mix_heavy_light.raw"), ("b", "SILAC heavy", "mix_heavy_light.raw")])
    assert sdrf_channel.problems(p) == []


def test_a_multiplexed_study_with_one_channel_is_a_problem(tmp_path):
    p = sdrf(tmp_path, [("a", "SILAC heavy", "a.raw"), ("b", "SILAC heavy", "b.raw")])
    assert [k for k, _ in sdrf_channel.problems(p)] == ["one channel"]


def test_tmt_with_several_channels_and_label_free_are_clean(tmp_path):
    p = sdrf(tmp_path, [("a", "TMT126", "a.raw"), ("b", "TMT127N", "a.raw")])
    assert sdrf_channel.problems(p) == []
    q = sdrf(tmp_path, [("a", "NT=label free sample;AC=MS:1002038", "a.raw")])
    assert sdrf_channel.problems(q) == []


def test_section_names_the_findings_and_says_clean_otherwise(tmp_path):
    bad = sdrf(tmp_path, [("a", "SILAC heavy", "x_light.raw")])
    assert "BLOCKER" in sdrf_channel.section(bad)
    ok = sdrf(tmp_path, [("a", "SILAC light", "x_light.raw"), ("b", "SILAC heavy", "x_heavy.raw")])
    assert "BLOCKER" not in sdrf_channel.section(ok)
