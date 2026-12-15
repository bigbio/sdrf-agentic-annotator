"""Each annotating prompt must tell the agent to keep a correct accession that a
checker cannot resolve, instead of deleting it to make the check pass.

Regression: the refine prompt required `sdrf-tools check` to report no issues,
so when the check could not resolve UNIMOD:2114 (Lactylation) or MOD:02094 the
agent removed both correct accessions to get a clean check."""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
MODULES = ["sdrf_annotate", "sdrf_refine", "sdrf_revise"]


@pytest.mark.parametrize("module", MODULES)
def test_prompt_keeps_unresolved_accessions(module):
    text = (ROOT / "modules" / "local" / module / "main.nf").read_text()
    assert "Never delete a correct accession to make the check pass" in text
    assert "https://www.unimod.org/obo/unimod.obo" in text


def test_refine_no_longer_demands_a_clean_check():
    text = (ROOT / "modules" / "local" / "sdrf_refine" / "main.nf").read_text()
    assert 'must not report "ISSUES FOUND"' not in text
