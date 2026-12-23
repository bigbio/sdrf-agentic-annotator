"""Tests for bin/sdrf_organism_part.py, the organism-part section of the reviewer's checks.

The rule itself lives in sdrf-skills (tools.organism_part, `sdrf-tools rules`); these tests need a pinned
sdrf-skills checkout that has it, and are skipped otherwise.
"""
import pytest

import sdrf_organism_part

HEAD = "source name\tcharacteristics[organism]\tcharacteristics[organism part]\tcharacteristics[cell line]\tassay name\n"


def sdrf(tmp_path, rows):
    p = tmp_path / "PXD1.sdrf.tsv"
    p.write_text(HEAD + "".join("\t".join(r) + "\n" for r in rows))
    return p


class NoMatch:
    entry = None
    match_type = "none"


class NoCellLines:
    def find(self, name):
        return NoMatch()


class StaticKinds:
    def kind(self, organism):
        return "multicellular" if organism.lower() == "homo sapiens" else None


def section(path):
    return sdrf_organism_part.section(path, taxonomy=StaticKinds(), celllines=NoCellLines())


def test_a_placeholder_organism_part_is_a_blocker(tmp_path):
    pytest.importorskip("tools.organism_part")
    text = section(sdrf(tmp_path, [("s1", "homo sapiens", "cell culture", "HeLa", "run1")]))
    assert text.startswith("## Organism part") and "BLOCKER" in text and "cell culture" in text


def test_not_available_on_a_multicellular_organism_is_a_blocker(tmp_path):
    pytest.importorskip("tools.organism_part")
    text = section(sdrf(tmp_path, [("s1", "homo sapiens", "not available", "not applicable", "run1")]))
    assert "BLOCKER" in text


def test_a_tissue_passes(tmp_path):
    pytest.importorskip("tools.organism_part")
    text = section(sdrf(tmp_path, [("s1", "homo sapiens", "liver", "not applicable", "run1")]))
    assert "BLOCKER" not in text and "WARNING" not in text


def test_the_blocker_text_says_the_dataset_goes_to_manual_curation(tmp_path):
    pytest.importorskip("tools.organism_part")
    text = section(sdrf(tmp_path, [("s1", "homo sapiens", "not available", "not applicable", "run1")]))
    assert "manual curation" in text


def test_without_the_shared_rule_the_section_says_it_did_not_run(tmp_path, monkeypatch):
    monkeypatch.setattr(sdrf_organism_part, "_rule", lambda: None)
    text = sdrf_organism_part.section(sdrf(tmp_path, [("s1", "homo sapiens", "cell culture", "HeLa", "run1")]))
    assert text.startswith("## Organism part") and "not run" in text.lower() and "BLOCKER" not in text


def test_a_rule_that_raises_is_reported_not_raised(tmp_path, monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("boom")
    monkeypatch.setattr(sdrf_organism_part, "_rule", lambda: broken)
    text = sdrf_organism_part.section(sdrf(tmp_path, [("s1", "homo sapiens", "liver", "x", "run1")]), taxonomy=StaticKinds(), celllines=NoCellLines())
    assert "could not run" in text and "boom" in text
