"""Tests for bin/sdrf_declare.py. Run with: PYTHONPATH=bin python -m pytest tests/python"""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import sdrf_declare

SCRIPT = Path(sdrf_declare.__file__)
VERSION = "comment[sdrf version]"
TEMPLATE = "comment[sdrf template]"
TOOL = "comment[sdrf annotation tool]"


def test_a_1x_version_and_core_templates_are_raised_and_other_templates_kept():
    rows = [
        ["source name", VERSION, TEMPLATE, TEMPLATE, TEMPLATE, TEMPLATE, "comment[data file]"],
        ["a", "v1.1.0", "NT=ms-proteomics;VV=v1.1.0", "NT=human;VV=v1.1.0", "base v1.1.0", "sample-metadata v1.0.0", "a.raw"],
        ["b", "", "NT=ms-proteomics;VV=v1.1.0", "NT=human;VV=v1.1.0", "base v1.1.0", "sample-metadata v1.0.0", "b.raw"],
    ]
    out = sdrf_declare.declare([list(r) for r in rows])
    assert out[0] == rows[0]
    assert out[1] == ["a", "v2.0.0", "NT=ms-proteomics;VV=v2.0.0", "NT=human;VV=v1.1.0", "base v2.0.0", "sample-metadata v2.0.0", "a.raw"]
    assert out[2][1] == "v2.0.0"


def test_a_2x_declaration_and_an_unreadable_version_are_kept():
    rows = [[VERSION, TEMPLATE, TEMPLATE], ["v2.0.0", "NT=ms-proteomics;VV=v2.0.0", "NT=cell-lines;VV=v1.1.0"], ["latest", "NT=ms-proteomics;VV=v2.1.0", "dia-acquisition v1.1.0"]]
    assert sdrf_declare.declare([list(r) for r in rows]) == rows


def test_a_missing_version_column_goes_before_the_templates_or_the_factor_values():
    out = sdrf_declare.declare([["source name", TEMPLATE, "factor value[disease]"], ["a", "NT=ms-proteomics;VV=v2.0.0", "normal"]])
    assert out == [["source name", VERSION, TEMPLATE, "factor value[disease]"], ["a", "v2.0.0", "NT=ms-proteomics;VV=v2.0.0", "normal"]]
    out = sdrf_declare.declare([["source name", "comment[data file]", "factor value[disease]"], ["a", "a.raw", "normal"]])
    assert out == [["source name", "comment[data file]", VERSION, "factor value[disease]"], ["a", "a.raw", "v2.0.0", "normal"]]


def test_tool_metadata_becomes_the_annotation_tool_column():
    out = sdrf_declare.declare([["source name", VERSION, "comment[tool metadata]", "comment[data file]"], ["a", "v2.0.0", "lesSDRF v0.1.0", "a.raw"]])
    assert out == [["source name", VERSION, TOOL, "comment[data file]"], ["a", "v2.0.0", "lesSDRF v0.1.0", "a.raw"]]
    # Both columns: the legacy one goes
    out = sdrf_declare.declare([["source name", VERSION, "comment[tool metadata]", TOOL], ["a", "v2.0.0", "lesSDRF v0.1.0", "manual curation"]])
    assert out == [["source name", VERSION, TOOL], ["a", "v2.0.0", "manual curation"]]
    # ... but its value fills a row where the 2.0.0 column says nothing
    out = sdrf_declare.declare([["source name", VERSION, "comment[tool metadata]", TOOL], ["a", "v2.0.0", "lesSDRF v0.1.0", "not available"], ["b", "v2.0.0", "lesSDRF v0.1.0", ""]])
    assert out == [["source name", VERSION, TOOL], ["a", "v2.0.0", "lesSDRF v0.1.0"], ["b", "v2.0.0", "lesSDRF v0.1.0"]]


def test_a_file_that_needs_no_change_is_copied_byte_for_byte(tmp_path):
    src = tmp_path / "in.tsv"
    raw = b"source name\tcomment[sdrf version]\r\n\r\na\tv2.0.0"
    src.write_bytes(raw)
    manifest = tmp_path / "m.json"
    manifest.write_text(json.dumps({"artifact_sha256": hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest()}))
    subprocess.run([sys.executable, str(SCRIPT), str(src), str(tmp_path / "out.tsv"), "--manifest", str(manifest), "--manifest-out", str(tmp_path / "m2.json")], check=True)
    assert (tmp_path / "out.tsv").read_bytes() == raw
    assert not (tmp_path / "m2.json").exists()


def test_a_declared_file_has_its_manifest_bound_to_the_new_content(tmp_path):
    src = tmp_path / "in.tsv"
    raw = b"source name\tcomment[sdrf version]\tcomment[sdrf template]\na\tv1.1.0\tNT=ms-proteomics;VV=v1.1.0"
    src.write_bytes(raw)
    manifest = tmp_path / "m.json"
    manifest.write_text(json.dumps({"artifact_sha256": hashlib.sha256(raw).hexdigest(), "claims": []}))
    dst = tmp_path / "out.tsv"
    subprocess.run([sys.executable, str(SCRIPT), str(src), str(dst), "--manifest", str(manifest), "--manifest-out", str(tmp_path / "m2.json")], check=True)
    # A missing final newline stays missing
    assert dst.read_bytes() == b"source name\tcomment[sdrf version]\tcomment[sdrf template]\na\tv2.0.0\tNT=ms-proteomics;VV=v2.0.0"
    assert json.loads((tmp_path / "m2.json").read_text()) == {"artifact_sha256": hashlib.sha256(dst.read_bytes()).hexdigest(), "claims": []}
    assert src.read_bytes() == raw


def test_a_scope_on_the_renamed_tool_column_is_dropped_from_the_rebound_manifest(tmp_path):
    # manifest-scope would find no comment[tool metadata] in the declared SDRF and fail the claim, and it refuses a
    # scope on comment[sdrf annotation tool] (an SDRF metadata column): the claim stays, without its scope
    src = tmp_path / "in.tsv"
    raw = b"source name\tcomment[sdrf version]\tcomment[tool metadata]\tcomment[instrument]\na\tv2.0.0\tlesSDRF v1\tNT=Q Exactive\n"
    src.write_bytes(raw)
    tool = {"id": "c1", "location": "comment[tool metadata]", "value": "lesSDRF v1", "scope": {"column": "Comment[Tool Metadata]", "basis": "direct", "all_rows": True}}
    instrument = {"id": "c2", "location": "comment[instrument]", "value": "NT=Q Exactive", "scope": {"column": "comment[instrument]", "basis": "direct", "all_rows": True}}
    manifest = tmp_path / "m.json"
    manifest.write_text(json.dumps({"artifact_sha256": hashlib.sha256(raw).hexdigest(), "claims": [tool, instrument]}))
    dst = tmp_path / "out.tsv"
    assert sdrf_declare.main([str(src), str(dst), "--manifest", str(manifest), "--manifest-out", str(tmp_path / "m2.json")]) == 0
    out = json.loads((tmp_path / "m2.json").read_text())
    assert out["artifact_sha256"] == hashlib.sha256(dst.read_bytes()).hexdigest()
    assert out["claims"] == [{k: v for k, v in tool.items() if k != "scope"}, instrument]


def test_a_declared_file_gets_its_validation_with_a_validation_of_the_declared_sdrf(tmp_path, monkeypatch):
    # The agent's validation output is of the SDRF before the declarations: the review and the published folder get
    # it with the validation of the file they see
    src = tmp_path / "in.tsv"
    src.write_bytes(b"source name\tcomment[sdrf version]\na\tv1.1.0\n")
    validation = tmp_path / "v.txt"
    validation.write_text("agent validation\n")
    seen = []
    monkeypatch.setattr(sdrf_declare, "validate", lambda path: seen.append(path) or (1, "ERROR: something"))
    dst = tmp_path / "out.tsv"
    assert sdrf_declare.main([str(src), str(dst), "--validation", str(validation), "--validation-out", str(tmp_path / "v2.txt")]) == 0
    assert seen == [str(dst)]
    text = (tmp_path / "v2.txt").read_text()
    assert text.startswith("agent validation\n")
    assert "parse_sdrf validate-sdrf" in text and "(exit 1)" in text and "ERROR: something" in text
    assert validation.read_text() == "agent validation\n"
    # An unchanged SDRF keeps its validation: none is written
    src.write_bytes(b"source name\tcomment[sdrf version]\na\tv2.0.0\n")
    assert sdrf_declare.main([str(src), str(tmp_path / "out2.tsv"), "--validation", str(validation), "--validation-out", str(tmp_path / "v3.txt")]) == 0
    assert not (tmp_path / "v3.txt").exists()
