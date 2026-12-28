"""A multiplexed SDRF whose evidence manifest says its channel-to-sample map is inferred or unconfirmed must
fail review. Regression: refined SDRFs passed review although the manifest said the 5/5 control/mutant split
"is inferred from the deposited reporter-ion intensities" (PXD013730) or that the channel order "is not
confirmed by any source" (PXD017314)."""
import json

import sdrf_channel_source as cs

HEAD = "source name\tcomment[label]\tcomment[data file]\n"
TMT = [("s1", "TMT126", "a.raw"), ("s2", "TMT127N", "a.raw"), ("s3", "TMT127C", "a.raw")]
LF = [("s1", "label free sample", "a.raw"), ("s2", "label free sample", "b.raw")]


def files(tmp_path, rows, manifest):
    s = tmp_path / "PXD1.sdrf.tsv"
    s.write_text(HEAD + "".join("\t".join(r) + "\n" for r in rows))
    m = tmp_path / "PXD1.evidence.json"
    m.write_text(json.dumps(manifest))
    return s, m


def claim(text, location="characteristics[genotype] rows 1-3"):
    return {"claims": [{"id": "c", "location": location, "value": "x", "source_ids": ["paper"], "evidence": text}]}


def test_channel_split_inferred_from_reporter_intensities_is_flagged(tmp_path):
    s, m = files(tmp_path, TMT, claim("Individual mouse identities per TMT channel are not published. The 5/5 "
                                      "control-vs-mutant split and the channel assignment are inferred from the "
                                      "deposited reporter-ion intensities."))
    assert cs.findings(s, m)


def test_channel_order_not_confirmed_by_any_source_is_flagged(tmp_path):
    s, m = files(tmp_path, TMT, {"limitations": ["The six channels used here and the order in which they are "
                                                 "assigned to samples are the baseline SDRF's; they are not "
                                                 "confirmed by any source."]})
    assert cs.findings(s, m)


def test_uncertainty_on_the_label_column_is_flagged(tmp_path):
    s, m = files(tmp_path, TMT, {"uncertainties": [{"column": "comment[label]", "reason": "which reporter channel "
                                                    "holds which donor is not stated", "candidate_sources": []}]})
    assert cs.findings(s, m)


def test_channel_map_stated_in_a_table_is_clean(tmp_path):
    s, m = files(tmp_path, TMT, claim("Table S1 assigns TMT126 to WT-1, TMT127N to WT-2 and TMT127C to KO-1."))
    assert cs.findings(s, m) == []


def test_negated_inference_is_clean(tmp_path):
    s, m = files(tmp_path, TMT, claim("The channel map is copied from Table S1; it is not inferred from intensities."))
    assert cs.findings(s, m) == []


def test_inference_about_something_else_is_clean(tmp_path):
    s, m = files(tmp_path, TMT, claim("The chromatography duration is inferred from the programmed method length."))
    assert cs.findings(s, m) == []


def test_label_free_study_is_out_of_scope(tmp_path):
    s, m = files(tmp_path, LF, claim("Which sample each channel holds is inferred from the run order."))
    assert cs.findings(s, m) == []


def test_section_says_blocker_when_flagged_and_clean_otherwise(tmp_path):
    s, m = files(tmp_path, TMT, claim("The channel assignment is inferred from reporter-ion ratios."))
    text = cs.section(s, m)
    assert text.startswith("## Channel map source")
    assert "BLOCKER" in text and "inferred from reporter-ion ratios" in text
    s2, m2 = files(tmp_path, TMT, claim("Table S1 assigns each TMT channel to a sample."))
    assert "BLOCKER" not in cs.section(s2, m2)


def test_missing_or_broken_manifest_is_reported_not_a_crash(tmp_path):
    s, _ = files(tmp_path, TMT, {})
    assert "could not" in cs.section(s, tmp_path / "missing.json")
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    assert "BLOCKER" not in cs.section(s, bad)


def test_phrases_that_only_look_like_admissions_are_clean(tmp_path):
    for text in ("It changes no source name, replicate number, label or factor value.",
                 "The channel-to-sample assignment is taken from the paper, not from the file order.",
                 "Table S1 row 'SKM 3' reverses the channel order of the other two runs.",
                 "No source states whether the second plate is a re-injection; the deposit never labels them.",
                 "The channel's sample is left not available instead of a guess."):
        s, m = files(tmp_path, TMT, claim(text))
        assert cs.findings(s, m) == [], text


def test_locators_quote_sources_and_are_not_read(tmp_path):
    s, m = files(tmp_path, TMT, {"claims": [{"id": "c", "location": "comment[label]", "value": "TMT126",
                                             "evidence": "Table S1 gives the map.",
                                             "locators": {"supp": "column 'reporter ion intensity of 126 (unknown)'"}}]})
    assert cs.findings(s, m) == []


def test_channel_stated_by_no_source_is_flagged(tmp_path):
    s, m = files(tmp_path, TMT, claim("Which channel held which morph is stated by no source."))
    assert cs.findings(s, m)


def test_open_question_on_the_label_column_without_channel_words_is_flagged(tmp_path):
    s, m = files(tmp_path, TMT, {"uncertainties": [{"column": "comment[label]", "reason": "Which sample goes where is open."}]})
    assert cs.findings(s, m)


def test_string_limitations_and_dict_claims_are_read(tmp_path):
    s, m = files(tmp_path, TMT, {"limitations": "The TMT map is inferred from reporter-ion intensities."})
    assert cs.findings(s, m)
    s, m = files(tmp_path, TMT, {"claims": {"id": "c", "evidence": "The channel assignment is inferred."}})
    assert cs.findings(s, m)


def test_complex_is_not_a_plex_word_and_eg_does_not_cut_a_sentence(tmp_path):
    s, m = files(tmp_path, TMT, claim("The complex composition is unknown."))
    assert cs.findings(s, m) == []
    s, m = files(tmp_path, TMT, claim("TMT channels inferred (e.g. from ratios) for the second set."))
    assert cs.findings(s, m)[0][1].endswith("second set.")
