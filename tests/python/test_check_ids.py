"""Every check finding has a stable id, `<module>.<kind>`, that pattern cards can name."""
import pytest

import sdrf_channel
import sdrf_design
import sdrf_label

HEAD = "source name\tcomment[label]\tcomment[modification parameters]\tcomment[data file]\n"
TMT = "NT=TMT126;AC=MS:1002616"
SILAC_HEAVY = "SILAC heavy"
OX = "NT=Oxidation;AC=UNIMOD:35;TA=M;MT=Variable"

CASES = {
    "label.channel-term": [("s1", TMT, "NT=TMT126;AC=PRIDE:0000516", "a.raw")],
    "label.reagent-protein-nterm": [("s1", TMT, "NT=TMT6plex;AC=UNIMOD:737;PP=Protein N-term;MT=Fixed", "a.raw")],
    "label.reagent-position": [("s1", TMT, "NT=TMT6plex;AC=UNIMOD:737;TA=K;PP=Any N-term;MT=Fixed", "a.raw")],
    "label.terminus-both": [("s1", TMT, "NT=Acetyl;AC=UNIMOD:1;TA=Protein N-term;PP=Protein N-term;MT=Variable", "a.raw")],
    "label.terminus-in-ta": [("s1", TMT, "NT=Acetyl;AC=UNIMOD:1;TA=Protein N-term;MT=Variable", "a.raw")],
    "label.bare-silac": [("s1", "SILAC light", OX, "a.raw"), ("s2", SILAC_HEAVY, OX, "a.raw")],
}


def sdrf(tmp_path, rows, head=HEAD):
    p = tmp_path / "PXD1.sdrf.tsv"
    p.write_text(head + "".join("\t".join(r) + "\n" for r in rows))
    return p


@pytest.mark.parametrize("expected", sorted(CASES))
def test_position_finding_has_its_id(tmp_path, expected):
    f = sdrf(tmp_path, CASES[expected])
    assert [i for i, _ in sdrf_label.position_findings(f)] == [expected]


@pytest.mark.parametrize("expected", sorted(CASES))
def test_position_problems_is_the_text_of_the_findings(tmp_path, expected):
    f = sdrf(tmp_path, CASES[expected])
    assert sdrf_label.position_problems(f) == [t for _, t in sdrf_label.position_findings(f)]


def test_label_ids_are_listed():
    assert set(CASES) | {"label.label-free-but-labelled"} == set(sdrf_label.CHECK_IDS)


def test_check_id_rule():
    assert sdrf_design.check_id("id_factor") == "design.id-factor"
    assert sdrf_channel.check_id("one channel") == "channel.one-channel"
    assert sdrf_channel.check_id("duplicate modification") == "channel.duplicate-modification"


def test_design_and_channel_ids_are_listed():
    assert {sdrf_design.check_id(k) for k in ("cue", "id_factor", "hollow", "sentinels", "uniform")} == set(sdrf_design.CHECK_IDS)
    assert {sdrf_channel.check_id(k) for k in ("file name", "one channel", "same sample", "duplicate modification")} \
        == set(sdrf_channel.CHECK_IDS)


# ---------------------------------------------------------------- card ids in the check sections

import sdrf_checks  # noqa: E402

CARDS = {"label.reagent-position": "reagent-sites", "label.bare-silac": "silac-label-mods",
         "design.hollow": "factor-values", "channel.one-channel": "tmt-channel-map"}


def test_label_section_appends_card_id(tmp_path):
    f = sdrf(tmp_path, CASES["label.reagent-position"])
    lines = [line for line in sdrf_label.section(f, cards=CARDS).splitlines() if line.startswith("- ")]
    assert lines and all(line.endswith(" (pattern card: reagent-sites)") for line in lines)


def test_label_section_leaves_findings_without_a_card_alone(tmp_path):
    f = sdrf(tmp_path, CASES["label.terminus-in-ta"])
    assert sdrf_label.section(f, cards=CARDS) == sdrf_label.section(f)


@pytest.mark.parametrize("expected", sorted(CASES))
def test_label_section_unchanged_without_cards(tmp_path, expected):
    f = sdrf(tmp_path, CASES[expected])
    assert sdrf_label.section(f, cards=None) == sdrf_label.section(f) == sdrf_label.section(f, cards={})


def test_design_section_appends_card_id(tmp_path):
    head = "source name\tcomment[data file]\tfactor value[treatment]\n"
    f = sdrf(tmp_path, [("s1", "a.raw", "not available"), ("s2", "b.raw", "not available")], head=head)
    text = sdrf_design.section(f, cards=CARDS)
    assert any(line.startswith("- hollow:") and line.endswith("(pattern card: factor-values)") for line in text.splitlines())
    assert sdrf_design.section(f) == text.replace(" (pattern card: factor-values)", "")


def test_channel_section_appends_card_id(tmp_path):
    f = sdrf(tmp_path, [("s1", TMT, OX, "a.raw"), ("s2", TMT, OX, "b.raw")])
    text = sdrf_channel.section(f, cards=CARDS)
    assert any(line.startswith("- one channel:") and line.endswith("(pattern card: tmt-channel-map)") for line in text.splitlines())
    assert sdrf_channel.section(f) == text.replace(" (pattern card: tmt-channel-map)", "")


def test_report_reads_cards_dir(tmp_path):
    cards = tmp_path / "cards"
    cards.mkdir()
    (cards / "reagent-sites.md").write_text("---\nid: reagent-sites\ntitle: t\ntriggers:\n  label: [TMT]\n"
                                            "check: label.reagent-position\npriority: 1\nsource: PXD000001\n---\n## Correct\n")
    f = sdrf(tmp_path, CASES["label.reagent-position"])
    text = sdrf_checks.report(f, run=lambda cmd: (0, "ok"), cards_dir=cards)
    assert "(pattern card: reagent-sites)" in text
    assert "(pattern card:" not in sdrf_checks.report(f, run=lambda cmd: (0, "ok"))


def test_report_keeps_the_checks_when_a_card_cannot_be_mapped(tmp_path):
    cards = tmp_path / "cards"
    cards.mkdir()
    (cards / "bad.md").write_text("---\nid: bad\ntitle: t\ntriggers: {}\ncheck: 5\npriority: 1\nsource: PXD000001\n---\n## Correct\n")
    f = sdrf(tmp_path, CASES["label.reagent-position"])
    text = sdrf_checks.report(f, run=lambda cmd: (0, "ok"), cards_dir=cards)
    assert text == sdrf_checks.report(f, run=lambda cmd: (0, "ok"))
