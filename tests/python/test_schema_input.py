"""The samplesheet accepts PXD accessions, and MSV accessions of MassIVE datasets without one."""

import json
import re
from pathlib import Path

import pytest

SCHEMA = json.loads((Path(__file__).parents[2] / "assets" / "schema_input.json").read_text())
PATTERN = re.compile(SCHEMA["items"]["properties"]["pxd"]["pattern"])


@pytest.mark.parametrize("accession", ["PXD074155", "MSV000094829"])
def test_accepts(accession):
    assert PATTERN.search(accession)


@pytest.mark.parametrize("accession", ["PXD07415", "PXD0741555", "MSV94829", "MSV0000948290", "JPST000001", "xPXD074155", ""])
def test_rejects(accession):
    assert not PATTERN.search(accession)
