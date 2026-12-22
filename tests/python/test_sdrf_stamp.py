"""Tests for bin/sdrf_stamp.py. Run with: PYTHONPATH=bin python -m pytest tests/python"""
import sdrf_stamp

TOOL = "comment[sdrf annotation tool]"


def test_replaces_manual_curation_in_every_row():
    rows = [["source name", "comment[sdrf template]", TOOL, "comment[data file]"], ["a", "NT=x;VV=v1", "manual curation", "a.raw"], ["b", "NT=x;VV=v1", "manual curation", "b.raw"]]
    out = sdrf_stamp.stamp(rows, "0.1.0dev")
    assert [r[2] for r in out[1:]] == ["NT=sdrf-agentic-annotator;VV=v0.1.0dev"] * 2
    assert out[0] == rows[0] and [r[3] for r in out[1:]] == ["a.raw", "b.raw"]


def test_adds_the_column_after_the_last_template_column():
    rows = [["source name", "comment[sdrf template]", "comment[sdrf template]", "comment[data file]"], ["a", "t1", "t2", "a.raw"]]
    out = sdrf_stamp.stamp(rows, "1.2.3")
    assert out[0] == ["source name", "comment[sdrf template]", "comment[sdrf template]", TOOL, "comment[data file]"]
    assert out[1] == ["a", "t1", "t2", "NT=sdrf-agentic-annotator;VV=v1.2.3", "a.raw"]


def test_samples_are_numbered_in_order_of_first_appearance():
    rows = [["source name", "comment[data file]"], ["MCF10A_dense", "a.raw"], ["MCF10A_sparse", "b.raw"], ["MCF10A_dense", "c.raw"]]
    out, pairs = sdrf_stamp.name_samples(rows, "PXD000001")
    assert [r[0] for r in out[1:]] == ["PXD000001-Sample-1", "PXD000001-Sample-2", "PXD000001-Sample-1"]
    assert pairs == [("MCF10A_dense", "PXD000001-Sample-1"), ("MCF10A_sparse", "PXD000001-Sample-2")]
    assert [r[1] for r in out[1:]] == ["a.raw", "b.raw", "c.raw"]


def test_a_file_without_a_source_name_column_is_left_alone():
    rows = [["assay name", "comment[data file]"], ["a", "a.raw"]]
    out, pairs = sdrf_stamp.name_samples(rows, "PXD000001")
    assert out == rows and pairs == []


def test_quotes_in_cells_are_kept_as_they_are(tmp_path):
    import subprocess
    import sys
    from pathlib import Path

    src = tmp_path / "in.tsv"
    src.write_text('source name\tcharacteristics[organism]\na\t5" end\nb\t"quoted"\n')
    dst = tmp_path / "out.tsv"
    script = Path(sdrf_stamp.__file__)
    subprocess.run([sys.executable, str(script), str(src), str(dst), "1.0.0", "PXD1", str(tmp_path / "names.tsv")], check=True)
    rows = [line.split("\t") for line in dst.read_text().splitlines()]
    assert [r[1] for r in rows[1:]] == ['5" end', '"quoted"']


def test_a_missing_final_newline_stays_missing(tmp_path):
    import subprocess
    import sys
    from pathlib import Path

    script = Path(sdrf_stamp.__file__)
    for ending in ("", "\n"):
        src = tmp_path / f"in{len(ending)}.tsv"
        src.write_text("source name\tcomment[sdrf annotation tool]\nPXD1-Sample-1\tNT=x" + ending)
        dst = tmp_path / f"out{len(ending)}.tsv"
        subprocess.run([sys.executable, str(script), str(src), str(dst), "1.0.0"], check=True)
        assert dst.read_bytes().endswith(b"\n") == bool(ending)


def test_a_file_with_cr_line_endings_is_read_row_by_row(tmp_path):
    import subprocess
    import sys
    from pathlib import Path

    script = Path(sdrf_stamp.__file__)
    for ending in ("\r", ""):
        src = tmp_path / f"in{len(ending)}.tsv"
        src.write_bytes(("source name\tcomment[data file]\ra\ta.raw\rb\tb.raw" + ending).encode())
        dst = tmp_path / f"out{len(ending)}.tsv"
        subprocess.run([sys.executable, str(script), str(src), str(dst), "1.0.0", "PXD1", str(tmp_path / "names.tsv")], check=True)
        rows = [line.split("\t") for line in dst.read_text().split("\n")]
        assert [r[0] for r in rows] == ["source name", "PXD1-Sample-1", "PXD1-Sample-2"] + ([""] if ending else [])
        assert [r[1] for r in rows[1:3]] == ["a.raw", "b.raw"]
        assert dst.read_bytes().endswith(b"\n") == bool(ending)


def test_blank_lines_are_dropped_and_do_not_crash_the_stamp(tmp_path):
    import subprocess
    import sys
    from pathlib import Path

    script = Path(sdrf_stamp.__file__)
    # An LF-CR pair and a trailing blank line both read as an empty row
    src = tmp_path / "in.tsv"
    src.write_bytes(b"source name\tcomment[data file]\n\ra\ta.raw\n\nb\tb.raw\n\n")
    dst = tmp_path / "out.tsv"
    subprocess.run([sys.executable, str(script), str(src), str(dst), "1.0.0", "PXD1", str(tmp_path / "names.tsv")], check=True)
    assert dst.read_text() == "source name\tcomment[data file]\tcomment[sdrf annotation tool]\n" \
        "PXD1-Sample-1\ta.raw\tNT=sdrf-agentic-annotator;VV=v1.0.0\nPXD1-Sample-2\tb.raw\tNT=sdrf-agentic-annotator;VV=v1.0.0\n"


def test_a_stamp_that_changes_no_cell_keeps_the_input_bytes(tmp_path):
    import subprocess
    import sys
    from pathlib import Path

    script = Path(sdrf_stamp.__file__)
    # Already stamped, with blank lines and CRLF: no cell changes, so no stamp entry follows and the bytes must stay
    src = tmp_path / "in.tsv"
    raw = b"source name\tcomment[sdrf annotation tool]\r\n\r\nPXD1-Sample-1\tNT=sdrf-agentic-annotator;VV=v1.0.0\r\n\n"
    src.write_bytes(raw)
    dst = tmp_path / "out.tsv"
    subprocess.run([sys.executable, str(script), str(src), str(dst), "1.0.0", "PXD1", str(tmp_path / "names.tsv")], check=True)
    assert dst.read_bytes() == raw
    assert (tmp_path / "names.tsv").read_text() == "original source name\tsource name\nPXD1-Sample-1\tPXD1-Sample-1\n"


def test_without_a_template_column_the_column_goes_before_the_factor_values():
    # Appending it would put a comment column after the factor values (sdrf-tools structure: factor-values-not-last)
    rows = [["source name", "comment[data file]", "factor value[disease]"], ["a", "a.raw", "normal"]]
    out = sdrf_stamp.stamp(rows, "1.2.3")
    assert out[0] == ["source name", "comment[data file]", TOOL, "factor value[disease]"]
    assert out[1] == ["a", "a.raw", "NT=sdrf-agentic-annotator;VV=v1.2.3", "normal"]
