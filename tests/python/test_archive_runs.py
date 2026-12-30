"""Tests for bin/archive_runs.py. Run with:
    PYTHONPATH=bin python -m pytest tests/python/test_archive_runs.py
"""
import json
import zipfile

import archive_runs
import pytest


def _zip(path, names, zip64=False):
    with zipfile.ZipFile(path, "w", allowZip64=True) as z:
        for n in names:
            z.writestr(zipfile.ZipInfo(n), b"x", compress_type=zipfile.ZIP_STORED)
    return path


def _reader(path):
    data = path.read_bytes()

    def read(start, end):  # inclusive byte range, like an HTTP Range header
        return data[start:end + 1]
    return read, len(data)


def test_members_runs_only(tmp_path):
    z = _zip(tmp_path / "raw.zip", ["Raw_files/PP1_TL_1.raw", "Raw_files/PP1_TL_2.raw", "Raw_files/readme.txt",
                                     "A_01.d/analysis.tdf", "A_01.d/analysis.tdf_bin", "A_02.d/analysis.tdf", "x.wiff",
                                     "x.wiff.scan", "__MACOSX/._PP1_TL_1.raw"])
    read, size = _reader(z)
    assert archive_runs.run_members(archive_runs.zip_names(read, size)) == [
        "A_01.d", "A_02.d", "PP1_TL_1.raw", "PP1_TL_2.raw", "x.wiff"]


def test_zip64(tmp_path):
    names = [f"r{i}.raw" for i in range(70000)]  # more than 65535 entries: the archive needs a ZIP64 end record
    z = _zip(tmp_path / "big.zip", names)
    read, size = _reader(z)
    got = archive_runs.zip_names(read, size)
    assert len(got) == 70000 and got[0] == "r0.raw"


def test_expand_files_json(tmp_path):
    z = _zip(tmp_path / "RAWFiles.zip", ["S1.d/analysis.tdf", "S2.d/analysis.tdf"])
    files = tmp_path / "files.json"
    files.write_text(json.dumps({"accession": "PXD1", "files": ["RAWFiles.zip", "extra.raw"], "other_files": [],
                                 "urls": {"RAWFiles.zip": "https://example/RAWFiles.zip"}}))
    read, size = _reader(z)
    archive_runs.expand(str(files), opener=lambda url: (read, size))
    d = json.loads(files.read_text())
    assert d["files"] == ["S1.d", "S2.d", "extra.raw"]
    assert d["archives"]["RAWFiles.zip"]["runs"] == 2
    assert d["deposited_files"] == ["RAWFiles.zip", "extra.raw"]


def test_expand_keeps_files_when_listing_fails(tmp_path):
    files = tmp_path / "files.json"
    files.write_text(json.dumps({"files": ["a.zip"], "urls": {"a.zip": "https://example/a.zip"}}))

    def broken(url):
        raise OSError("403 Forbidden")
    archive_runs.expand(str(files), opener=broken)
    d = json.loads(files.read_text())
    assert d["files"] == ["a.zip"] and "403" in d["archives"]["a.zip"]["error"]


def test_expand_without_archives_is_unchanged(tmp_path):
    files = tmp_path / "files.json"
    original = {"files": ["a.raw", "b.raw"], "urls": {}}
    files.write_text(json.dumps(original))
    archive_runs.expand(str(files), opener=lambda url: (_ for _ in ()).throw(AssertionError("no fetch")))
    assert json.loads(files.read_text()) == original


def _flaky(reader, failures):
    """An opener that fails `failures` times per URL (as a throttled FTP server does), then serves `reader`."""
    calls = {}

    def opener(url):
        calls[url] = calls.get(url, 0) + 1
        if calls[url] <= failures:
            raise OSError("<urlopen error [Errno 111] Connection refused>")
        return reader
    return opener, calls


def test_expand_retries_failed_archives_in_later_rounds(tmp_path):
    z = _zip(tmp_path / "a.zip", ["S1.raw"])
    files = tmp_path / "files.json"
    files.write_text(json.dumps({"files": ["a.zip", "b.raw"], "urls": {"a.zip": "https://example/a.zip"}}))
    opener, calls = _flaky(_reader(z), failures=2)
    waits = []
    archive_runs.expand(str(files), opener=opener, waits=(1, 2, 3), sleep=waits.append)
    d = json.loads(files.read_text())
    assert d["files"] == ["S1.raw", "b.raw"]
    assert d["archives"]["a.zip"]["runs"] == 1 and "error" not in d["archives"]["a.zip"]
    assert calls["https://example/a.zip"] == 3 and waits == [1, 2]


def test_expand_gives_up_after_the_last_round(tmp_path):
    files = tmp_path / "files.json"
    files.write_text(json.dumps({"files": ["a.zip"], "urls": {"a.zip": "https://example/a.zip"}}))
    opener, calls = _flaky(None, failures=99)
    waits = []
    archive_runs.expand(str(files), opener=opener, waits=(1, 2), sleep=waits.append)
    d = json.loads(files.read_text())
    assert d["files"] == ["a.zip"] and "Connection refused" in d["archives"]["a.zip"]["error"]
    assert calls["https://example/a.zip"] == 3 and waits == [1, 2]


def test_expand_retries_a_reply_that_is_not_a_zip(tmp_path):
    # a throttled server can answer the tail request with something that has no end-of-directory record
    z = _zip(tmp_path / "a.zip", ["S1.d/analysis.tdf"])
    good = _reader(z)
    junk = (lambda start, end: b"x" * (end - start + 1), 100)
    replies = [junk, good]
    files = tmp_path / "files.json"
    files.write_text(json.dumps({"files": ["a.zip"], "urls": {"a.zip": "https://example/a.zip"}}))
    archive_runs.expand(str(files), opener=lambda url: replies.pop(0), waits=(1,), sleep=lambda s: None)
    assert json.loads(files.read_text())["files"] == ["S1.d"]


def test_expand_does_not_wait_when_every_archive_lists(tmp_path):
    z = _zip(tmp_path / "a.zip", ["S1.raw"])
    files = tmp_path / "files.json"
    files.write_text(json.dumps({"files": ["a.zip"], "urls": {"a.zip": "https://example/a.zip"}}))
    waits = []
    archive_runs.expand(str(files), opener=lambda url: _reader(z), waits=(1, 2), sleep=waits.append)
    assert waits == []


def _clock(step):
    """A clock that advances `step` seconds per opener call, and the opener that advances it."""
    now = [0.0]

    def opener_for(reader):
        def opener(url):
            now[0] += step
            if reader is None:
                raise ConnectionRefusedError("Connection refused")
            return reader
        return opener
    return (lambda: now[0]), opener_for


def test_expand_stops_listing_when_the_time_budget_is_used(tmp_path):
    # a deposit with hundreds of zips at ~20 s per request would otherwise run past the task's time limit
    z = _zip(tmp_path / "a.zip", ["S1.raw"])
    files = tmp_path / "files.json"
    names = ["a.zip", "b.zip", "c.zip"]
    files.write_text(json.dumps({"files": names, "urls": {n: f"https://example/{n}" for n in names}}))
    clock, opener_for = _clock(10)
    archive_runs.expand(str(files), opener=opener_for(_reader(z)), budget=15, clock=clock)
    d = json.loads(files.read_text())
    assert d["files"] == ["S1.raw", "S1.raw", "c.zip"]  # a.zip and b.zip both list S1.raw
    assert d["archives"]["b.zip"]["runs"] == 1
    assert "time budget of 15 s" in d["archives"]["c.zip"]["error"]


def test_expand_starts_no_retry_round_past_the_time_budget(tmp_path):
    files = tmp_path / "files.json"
    files.write_text(json.dumps({"files": ["a.zip"], "urls": {"a.zip": "https://example/a.zip"}}))
    clock, opener_for = _clock(10)
    waits = []
    archive_runs.expand(str(files), opener=opener_for(None), waits=(1, 2), sleep=waits.append, budget=5, clock=clock)
    d = json.loads(files.read_text())
    assert waits == [] and d["files"] == ["a.zip"]
    assert "Connection refused" in d["archives"]["a.zip"]["error"]


def test_opener_reads_no_large_body_when_the_server_ignores_ranges(monkeypatch):
    class Reply:
        def __init__(self, status, length):
            self.status, self.headers, self.reads = status, {"Content-Length": str(length)}, 0

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            self.reads += 1
            return b"x" * 10

    large, small = Reply(200, archive_runs.WHOLE_FILE + 1), Reply(200, 10)
    monkeypatch.setattr(archive_runs.urllib.request, "urlopen", lambda req, timeout: large)
    with pytest.raises(ValueError, match="ignores byte ranges"):
        archive_runs.http_opener("https://example.org/a.zip")
    assert large.reads == 0
    monkeypatch.setattr(archive_runs.urllib.request, "urlopen", lambda req, timeout: small)
    assert archive_runs.http_opener("https://example.org/a.zip")[1] == 10
