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


HEAD_FULL = "source name\tcharacteristics[genotype]\tcomment[modification parameters]\tcomment[modification parameters]\tcomment[label]\tcomment[data file]\n"
K8 = "NT=Label:13C(6)15N(2);AC=UNIMOD:259;TA=K;MT=variable"


def full(tmp_path, rows):
    p = tmp_path / "PXD2.sdrf.tsv"
    p.write_text(HEAD_FULL + "".join("\t".join(r) + "\n" for r in rows))
    return p


def test_channels_of_one_sample_with_different_source_names_are_flagged(tmp_path):
    rows = [("S1", "wt", K8, "", "SILAC light", "a.raw"), ("S2", "wt", K8, "", "SILAC heavy", "a.raw"),
            ("S3", "wt", K8, "", "SILAC light", "b.raw"), ("S4", "wt", K8, "", "SILAC heavy", "b.raw")]
    assert "same sample" in [k for k, _ in sdrf_channel.problems(full(tmp_path, rows))]


def test_channels_that_differ_in_a_characteristic_are_different_samples(tmp_path):
    rows = [("S1", "wt", K8, "", "SILAC light", "a.raw"), ("S2", "ko", K8, "", "SILAC heavy", "a.raw")]
    assert sdrf_channel.problems(full(tmp_path, rows)) == []


def test_channels_that_share_the_source_name_are_clean(tmp_path):
    rows = [("S1", "wt", K8, "", "SILAC light", "a.raw"), ("S1", "wt", K8, "", "SILAC heavy", "a.raw")]
    assert sdrf_channel.problems(full(tmp_path, rows)) == []


def test_the_same_modification_in_two_columns_is_flagged(tmp_path):
    rows = [("S1", "wt", K8, K8, "SILAC heavy", "a.raw"), ("S2", "ko", K8, K8, "SILAC light", "a.raw")]
    assert "duplicate modification" in [k for k, _ in sdrf_channel.problems(full(tmp_path, rows))]


def test_a_same_sample_finding_alone_is_a_check_not_a_blocker(tmp_path):
    rows = [("S1", "wt", K8, "", "SILAC light", "a.raw"), ("S2", "wt", K8, "", "SILAC heavy", "a.raw")]
    text = sdrf_channel.section(full(tmp_path, rows))
    assert "CHECK" in text and "BLOCKER" not in text


HEAD_ASSAY = "source name\tassay name\tcharacteristics[genotype]\tcomment[label]\tcomment[data file]\n"


def with_assay(tmp_path, rows):
    p = tmp_path / "PXD3.sdrf.tsv"
    p.write_text(HEAD_ASSAY + "".join("\t".join(r) + "\n" for r in rows))
    return p


def test_channels_sharing_source_and_assay_name_are_flagged(tmp_path):
    """A pulse design shares the source name, but each channel needs its own assay name:
    parse_sdrf rejects a repeated source name + assay name pair."""
    rows = [("S1", "run1", "wt", "SILAC light", "run1.raw"), ("S1", "run1", "wt", "SILAC heavy", "run1.raw")]
    found = dict(sdrf_channel.problems(with_assay(tmp_path, rows)))
    assert "shared assay name" in found
    assert "run1-light" in found["shared assay name"] and "run1-heavy" in found["shared assay name"]
    assert "BLOCKER" in sdrf_channel.section(with_assay(tmp_path, rows))


def test_pulse_channels_with_their_own_assay_names_are_clean(tmp_path):
    rows = [("S1", "run1-light", "wt", "SILAC light", "run1.raw"),
            ("S1", "run1-heavy", "wt", "SILAC heavy", "run1.raw")]
    assert sdrf_channel.problems(with_assay(tmp_path, rows)) == []


def test_same_sample_advice_names_the_assay_name_rule(tmp_path):
    rows = [("S1", "wt", K8, "", "SILAC light", "a.raw"), ("S2", "wt", K8, "", "SILAC heavy", "a.raw")]
    assert "own assay name" in sdrf_channel.section(full(tmp_path, rows))
