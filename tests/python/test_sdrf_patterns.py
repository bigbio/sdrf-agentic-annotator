import json

import pytest

import sdrf_patterns

HEAD = "source name\tcomment[label]\tcomment[modification parameters]\tcomment[data file]\n"


def card(directory, cid, triggers, priority=2, check=None, body_extra=""):
    lines = [f"id: {cid}", f"title: Title of {cid}", "triggers:"]
    lines += [f"  {k}: {json.dumps(v)}" for k, v in triggers.items()]
    lines += [f"priority: {priority}", "source: PXD000001"]
    if check:
        lines.append(f"check: {json.dumps(check)}")
    body = f"## Correct\n\nrows of {cid}\n{body_extra}\n## Common mistake\n\nx\n\n## Why\n\ny\n\n## Where to find the values\n\nz\n"
    (directory / f"{cid}.md").write_text("---\n" + "\n".join(lines) + "\n---\n" + body)


def sdrf(tmp_path, rows, head=HEAD):
    p = tmp_path / "PXD1.sdrf.tsv"
    p.write_text(head + "".join("\t".join(r) + "\n" for r in rows))
    return p


def loaded(tmp_path):
    cards, errors = sdrf_patterns.load_cards(tmp_path / "cards")
    assert errors == []
    return {c["id"]: c for c in cards}


def test_label_trigger_matches_tmt_variants(tmp_path):
    (tmp_path / "cards").mkdir()
    card(tmp_path / "cards", "tmt", {"label": ["TMT"]})
    card(tmp_path / "cards", "silac", {"label": ["SILAC"]})
    f = sdrf(tmp_path, [("s1", "TMT126", "NT=TMT6plex;AC=UNIMOD:737;TA=K;MT=Fixed", "a.raw")])
    facts = sdrf_patterns.facts(sdrf=f)
    cards = loaded(tmp_path)
    assert sdrf_patterns.matches(cards["tmt"], facts)
    assert not sdrf_patterns.matches(cards["silac"], facts)


def test_label_trigger_matches_record_quantification(tmp_path):
    (tmp_path / "cards").mkdir()
    card(tmp_path / "cards", "silac", {"label": ["SILAC"]})
    rec = tmp_path / "pride.json"
    rec.write_text(json.dumps({"quantificationMethods": [{"name": "SILAC"}]}))
    assert sdrf_patterns.matches(loaded(tmp_path)["silac"], sdrf_patterns.facts(record=rec))


def test_modification_prefix_is_case_insensitive(tmp_path):
    (tmp_path / "cards").mkdir()
    card(tmp_path / "cards", "dm", {"modification": ["Dimethyl"]})
    f = sdrf(tmp_path, [("s1", "label free sample", "NT=dimethyl:2H(4);AC=UNIMOD:199;TA=K;MT=Fixed", "a.raw")])
    assert sdrf_patterns.matches(loaded(tmp_path)["dm"], sdrf_patterns.facts(sdrf=f))


def test_modification_from_search_settings(tmp_path):
    (tmp_path / "cards").mkdir()
    card(tmp_path / "cards", "ac", {"modification": ["Acetyl"]})
    settings = [{"field": "modification", "value": "Acetyl (Protein N-term)", "sentence": "s"}]
    assert sdrf_patterns.matches(loaded(tmp_path)["ac"], sdrf_patterns.facts(settings=settings))


def test_file_words_match_file_list_json(tmp_path):
    (tmp_path / "cards").mkdir()
    card(tmp_path / "cards", "fr", {"file_words": [r"(?i)_f\d{2}"]})
    files = tmp_path / "files.json"
    files.write_text(json.dumps({"files": [{"fileName": "x_f01.raw"}, "y.raw"]}))
    assert sdrf_patterns.matches(loaded(tmp_path)["fr"], sdrf_patterns.facts(files=files))


def test_record_words_match_record(tmp_path):
    (tmp_path / "cards").mkdir()
    card(tmp_path / "cards", "pulse", {"record_words": ["(?i)pulse"]})
    rec = tmp_path / "pride.json"
    rec.write_text(json.dumps({"title": "Turnover", "sampleProcessingProtocol": "Cells were pulsed SILAC labelled."}))
    assert sdrf_patterns.matches(loaded(tmp_path)["pulse"], sdrf_patterns.facts(record=rec))


def test_columns_prefix(tmp_path):
    (tmp_path / "cards").mkdir()
    card(tmp_path / "cards", "fv", {"columns": ["factor value["]})
    f = sdrf(tmp_path, [("s1", "label free sample", "x", "a.raw", "drug")],
             head=HEAD.rstrip("\n") + "\tfactor value[treatment]\n")
    assert sdrf_patterns.matches(loaded(tmp_path)["fv"], sdrf_patterns.facts(sdrf=f))


def test_cap_keeps_whole_cards_in_priority_order(tmp_path):
    (tmp_path / "cards").mkdir()
    for cid, prio in [("a", 3), ("b", 1), ("c", 2), ("d", 1), ("e", 2), ("f", 3)]:
        card(tmp_path / "cards", cid, {"record_words": ["x"]}, priority=prio)
    cards, _ = sdrf_patterns.load_cards(tmp_path / "cards")
    chosen, left = sdrf_patterns.select(cards, {"record_text": "x"}, max_cards=4)
    assert [c["id"] for c in chosen] == ["b", "d", "c", "e"]
    assert [c["id"] for c in left] == ["a", "f"]
    text = sdrf_patterns.render(chosen, left, [])
    assert "a, f" in text and "Title of b" in text and "Title of a" not in text


def test_char_cap(tmp_path):
    (tmp_path / "cards").mkdir()
    card(tmp_path / "cards", "big1", {"record_words": ["x"]}, body_extra="y" * 4000)
    card(tmp_path / "cards", "big2", {"record_words": ["x"]}, body_extra="y" * 4000)
    cards, _ = sdrf_patterns.load_cards(tmp_path / "cards")
    chosen, left = sdrf_patterns.select(cards, {"record_text": "x"}, max_chars=6000)
    assert [c["id"] for c in chosen] == ["big1"] and [c["id"] for c in left] == ["big2"]


def test_broken_card_is_skipped_and_reported(tmp_path):
    (tmp_path / "cards").mkdir()
    card(tmp_path / "cards", "good", {"record_words": ["x"]})
    (tmp_path / "cards" / "bad.md").write_text("---\nid: [unclosed\n---\nbody\n")
    (tmp_path / "cards" / "README.md").write_text("# index\n")
    cards, errors = sdrf_patterns.load_cards(tmp_path / "cards")
    assert [c["id"] for c in cards] == ["good"]
    assert len(errors) == 1 and "bad.md" in errors[0]


def test_no_match_text(tmp_path):
    text = sdrf_patterns.render([], [], [])
    assert text == "## Patterns that apply to this dataset\n\nNo pattern cards apply.\n"


def test_cli_without_inputs_writes_no_match(tmp_path):
    (tmp_path / "cards").mkdir()
    card(tmp_path / "cards", "a", {"label": ["TMT"]})
    out = tmp_path / "patterns.md"
    assert sdrf_patterns.main(["--cards", str(tmp_path / "cards"), "--out", str(out)]) == 0
    assert "No pattern cards apply." in out.read_text()


def test_cli_missing_cards_dir_exits_zero(tmp_path):
    out = tmp_path / "patterns.md"
    assert sdrf_patterns.main(["--cards", str(tmp_path / "nope"), "--out", str(out)]) == 0
    assert out.read_text().startswith("## Patterns that apply to this dataset")


def test_cli_renders_matching_card(tmp_path):
    (tmp_path / "cards").mkdir()
    card(tmp_path / "cards", "tmt", {"label": ["TMT"]})
    f = sdrf(tmp_path, [("s1", "TMT126", "x", "a.raw")])
    out = tmp_path / "patterns.md"
    sdrf_patterns.main(["--cards", str(tmp_path / "cards"), "--sdrf", str(f), "--out", str(out)])
    text = out.read_text()
    assert "### Title of tmt (tmt, from PXD000001)" in text
    assert "never copy them into this dataset" in text


def test_check_map(tmp_path):
    (tmp_path / "cards").mkdir()
    card(tmp_path / "cards", "silac", {"label": ["SILAC"]}, check="label.bare-silac")
    card(tmp_path / "cards", "fv", {"columns": ["factor value["]}, check=["design.hollow", "design.uniform"])
    cards, _ = sdrf_patterns.load_cards(tmp_path / "cards")
    assert sdrf_patterns.check_map(cards) == {"label.bare-silac": "silac", "design.hollow": "fv", "design.uniform": "fv"}


def test_label_trigger_matches_nt_labels(tmp_path):
    (tmp_path / "cards").mkdir()
    card(tmp_path / "cards", "silac", {"label": ["SILAC"]})
    card(tmp_path / "cards", "tmt", {"label": ["TMT"]})
    f = sdrf(tmp_path, [("s1", "NT=SILAC light;AC=PRIDE:0000326", "x", "a.raw"),
                        ("s2", "NT=SILAC heavy;AC=PRIDE:0000325", "x", "a.raw"),
                        ("s3", "NT=TMT126;AC=PRIDE:0000516", "x", "b.raw")])
    facts = sdrf_patterns.facts(sdrf=f)
    assert facts["label"] == {"silac", "tmt"}


def test_modification_from_record_ptms(tmp_path):
    (tmp_path / "cards").mkdir()
    card(tmp_path / "cards", "ac", {"modification": ["Acetyl"]})
    rec = tmp_path / "pride.json"
    rec.write_text(json.dumps({"identifiedPTMStrings": [{"name": "acetylated residue"}, "Acetyl"]}))
    assert sdrf_patterns.matches(loaded(tmp_path)["ac"], sdrf_patterns.facts(record=rec))


def test_cli_missing_cards_dir_says_no_cards(tmp_path):
    out = tmp_path / "patterns.md"
    sdrf_patterns.main(["--cards", str(tmp_path / "nope"), "--out", str(out)])
    assert "No pattern cards apply (no cards directory" in out.read_text()
    assert "could not be matched" not in out.read_text()


@pytest.mark.parametrize("max_chars", range(5700, 6201, 25))
def test_rendered_block_stays_within_the_char_cap(tmp_path, max_chars):
    (tmp_path / "cards").mkdir()
    for i in range(3):
        card(tmp_path / "cards", f"c{i}", {"record_words": ["x"]}, body_extra="y" * 1900)
    cards, _ = sdrf_patterns.load_cards(tmp_path / "cards")
    errors = ["bad.md: unreadable"]
    chosen, left = sdrf_patterns.select(cards, {"record_text": "x"}, max_chars=max_chars, errors=errors)
    assert len(sdrf_patterns.render(chosen, left, errors)) <= max_chars
    assert [c["id"] for c in chosen + left] == ["c0", "c1", "c2"]
