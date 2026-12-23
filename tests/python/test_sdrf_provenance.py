"""Tests for bin/sdrf_provenance.py. Run with: PYTHONPATH=bin python -m pytest tests/python

`sdrf-tools` is mocked by a script on PATH that logs its arguments and answers like `provenance append`.
The tests at the end run the real command when the sdrf-tools on PATH has it (bigbio/sdrf-skills#244), and
are skipped otherwise."""
import hashlib
import json
import os
import shutil
import subprocess
import sys

import pytest

import sdrf_provenance

HEADER = "source name\tcharacteristics[organism]\tcomment[data file]\tcomment[sdrf annotation tool]\n"
SDRF = HEADER + "a\thomo sapiens\ta.raw\tmanual curation\nb\thomo sapiens\tb.raw\tmanual curation\n"

FAKE = r"""#!/usr/bin/env python3
import json, os, sys
with open(os.environ["FAKE_LOG"], "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\n")
if "--review-report" in sys.argv and os.environ.get("FAKE_REFUSE_REPORT"):
    print("error: report.json is not a valid review report: verdict must be one of PASS, FAIL", file=sys.stderr)
    sys.exit(2)
if os.environ.get("FAKE_REFUSE_STEP") and os.environ["FAKE_REFUSE_STEP"] in sys.argv:
    print("error: the entry would make the record invalid", file=sys.stderr)
    sys.exit(2)
record = sys.argv[sys.argv.index("--record") + 1]
entries = json.load(open(record))["entries"] if os.path.exists(record) else []
step = sys.argv[sys.argv.index("--step") + 1]
entry = {"index": len(entries), "step": step}
if step == "review":
    entry["review"] = {"findings": [{"severity": "blocker"}, {"severity": "minor"}]}
    if "--verdict" in sys.argv:
        entry["review"]["verdict"] = sys.argv[sys.argv.index("--verdict") + 1]
    else:
        try:
            entry["review"]["verdict"] = json.load(open(sys.argv[sys.argv.index("--review-report") + 1]))["verdict"]
        except (ValueError, KeyError):
            pass
entries.append(entry)
json.dump({"entries": entries}, open(record, "w"))
print(f"{record}: entries[{len(entries) - 1}] {step}")
"""


@pytest.fixture
def tools(tmp_path, monkeypatch):
    """A mocked sdrf-tools; returns a function giving the argument lists of its calls."""
    bin_dir = tmp_path / "fakebin"
    bin_dir.mkdir()
    fake = bin_dir / "sdrf-tools"
    fake.write_text(FAKE.replace("#!/usr/bin/env python3", f"#!{sys.executable}"))
    fake.chmod(0o755)
    log = tmp_path / "calls.jsonl"
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_LOG", str(log))
    monkeypatch.delenv("FAKE_REFUSE_REPORT", raising=False)
    monkeypatch.delenv("FAKE_REFUSE_STEP", raising=False)
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    return lambda: [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def review_args(tmp_path, step, *extra, report='{"verdict": "PASS"}'):
    sdrf = write(tmp_path / "in" / "PXD1.sdrf.tsv", SDRF)
    manifest = write(tmp_path / "in" / "PXD1.evidence.json", "{}")
    review = write(tmp_path / "in" / "PXD1.review.json", report)
    return ["review", "PXD1", "--step", step, "--sdrf", str(sdrf), "--manifest", str(manifest), "--review", str(review),
            "--producer-model", "google/model-a", "--reviewer-model", "google/model-b", "--version", "0.1.0dev", *extra]


def option(call, name):
    return call[call.index(name) + 1]


# --- stamp-check ----------------------------------------------------------------------------------


def test_the_stamp_changes_only_source_name_and_the_annotation_tool(tmp_path):
    before = write(tmp_path / "before.tsv", SDRF)
    after = write(tmp_path / "after.tsv", SDRF.replace("a\thomo", "PXD1-Sample-1\thomo").replace("manual curation", "NT=sdrf-agentic-annotator;VV=v1"))
    changes, problems = sdrf_provenance.stamp_changes(before, after)
    assert problems == []
    assert changes == {"columns": ["source name", "comment[sdrf annotation tool]"], "cells_changed": 3}


def test_an_added_annotation_tool_column_counts_every_row(tmp_path):
    plain = "source name\tcomment[data file]\na\ta.raw\nb\tb.raw\n"
    stamped = "source name\tcomment[data file]\tcomment[sdrf annotation tool]\na\ta.raw\tNT=x\nb\tb.raw\tNT=x\n"
    changes, problems = sdrf_provenance.stamp_changes(write(tmp_path / "b.tsv", plain), write(tmp_path / "a.tsv", stamped))
    assert problems == [] and changes == {"columns": ["comment[sdrf annotation tool]"], "cells_changed": 2}


def test_a_stamp_that_changes_another_column_or_the_rows_is_refused(tmp_path, capsys):
    before = write(tmp_path / "before.tsv", SDRF)
    after = write(tmp_path / "after.tsv", SDRF.replace("b.raw", "c.raw"))
    _, problems = sdrf_provenance.stamp_changes(before, after)
    assert problems == ["columns other than source name and comment[sdrf annotation tool] changed: comment[data file]"]
    assert sdrf_provenance.main(["stamp-check", str(before), str(after)]) == 1
    assert "comment[data file]" in capsys.readouterr().err
    fewer = write(tmp_path / "fewer.tsv", SDRF.rsplit("b\t", 1)[0])
    _, problems = sdrf_provenance.stamp_changes(before, fewer)
    assert problems == ["the number of rows changed from 2 to 1"]


def test_stamp_check_prints_the_changes_and_ignores_line_endings(tmp_path, capsys):
    before = write(tmp_path / "before.tsv", SDRF.replace("\n", "\r\n"))
    after = write(tmp_path / "after.tsv", SDRF)
    assert sdrf_provenance.main(["stamp-check", str(before), str(after)]) == 0
    assert json.loads(capsys.readouterr().out) == {"columns": [], "cells_changed": 0}


def test_stamp_check_reads_a_file_with_cr_line_endings(tmp_path, capsys):
    before = tmp_path / "before.tsv"
    before.write_bytes(SDRF.replace("\n", "\r").encode())
    after = write(tmp_path / "after.tsv", SDRF.replace("a\thomo", "PXD1-Sample-1\thomo"))
    assert sdrf_provenance.main(["stamp-check", str(before), str(after)]) == 0
    assert json.loads(capsys.readouterr().out) == {"columns": ["source name"], "cells_changed": 1}


def test_line_endings_turns_cr_and_crlf_into_lf_and_keeps_a_missing_final_newline(tmp_path, capsys):
    for raw, lf in [("a\tb\rc\td\r", "a\tb\nc\td\n"), ("a\tb\r\nc\td", "a\tb\nc\td"), ("a\tb\nc\td\n", "a\tb\nc\td\n")]:
        src = tmp_path / "in" / "PXD1.sdrf.tsv"
        src.parent.mkdir(exist_ok=True)
        src.write_bytes(raw.encode())
        dst = tmp_path / "PXD1.sdrf.tsv"
        assert sdrf_provenance.main(["line-endings", str(src), str(dst)]) == 0
        assert dst.read_bytes() == lf.encode()
        assert ("turned into LF" in capsys.readouterr().out) == (raw != lf)


def test_stamp_check_sees_changed_quotes_in_other_columns(tmp_path, capsys):
    before = write(tmp_path / "before.tsv", SDRF.replace("homo sapiens", '"homo sapiens"'))
    after = write(tmp_path / "after.tsv", SDRF)
    assert sdrf_provenance.main(["stamp-check", str(before), str(after)]) == 1
    assert "characteristics[organism]" in capsys.readouterr().err


def test_a_removed_column_is_refused(tmp_path):
    before = write(tmp_path / "before.tsv", SDRF)
    after = write(tmp_path / "after.tsv", "".join("\t".join(line.split("\t")[:3]) + "\n" for line in SDRF.splitlines()))
    _, problems = sdrf_provenance.stamp_changes(before, after)
    assert problems == ["columns removed: comment[sdrf annotation tool]"]


# --- review ---------------------------------------------------------------------------------------


def test_annotate_starts_the_record_with_the_producer_then_the_review(tmp_path, tools):
    assert sdrf_provenance.main(review_args(tmp_path, "annotate")) == 0
    annotate, review = tools()
    assert annotate[:3] == ["provenance", "append", str(tmp_path / "in" / "PXD1.sdrf.tsv")]
    assert option(annotate, "--record") == "PXD1.provenance.json"
    assert option(annotate, "--step") == "annotate"
    assert (option(annotate, "--actor-kind"), option(annotate, "--actor-name"), option(annotate, "--role")) == ("agent", "sdrf-annotate", "producer")
    assert (option(annotate, "--model"), option(annotate, "--version")) == ("google/model-a", "0.1.0dev")
    assert option(annotate, "--evidence") == str(tmp_path / "in" / "PXD1.evidence.json")
    assert option(review, "--step") == "review"
    assert (option(review, "--actor-name"), option(review, "--role"), option(review, "--model")) == ("sdrf-adversarial-review", "reviewer", "google/model-b")
    assert option(review, "--review-report") == str(tmp_path / "in" / "PXD1.review.json")
    assert (tmp_path / "work" / "PXD1.provenance.json").exists()


def test_each_agent_entry_names_the_effort_of_its_stage_or_none(tmp_path, tools):
    assert sdrf_provenance.main(review_args(tmp_path, "annotate", "--producer-effort", "high", "--reviewer-effort", "low")) == 0
    annotate, review = tools()
    assert option(annotate, "--effort") == "high" and option(review, "--effort") == "low"
    earlier = write(tmp_path / "earlier" / "PXD1.provenance.json", json.dumps({"entries": [{"index": 0, "step": "annotate"}]}))
    previous = write(tmp_path / "previous" / "PXD1.sdrf.tsv", SDRF.replace("b.raw", "c.raw"))
    args = review_args(tmp_path, "revise", "--record", str(earlier), "--previous", str(previous), "--producer-model", "openai/producer", "--producer-effort", "xhigh")
    assert sdrf_provenance.main(args) == 0
    revise, review = tools()[2:]
    assert (option(revise, "--model"), option(revise, "--effort")) == ("openai/producer", "xhigh")
    assert "--effort" not in review


def test_the_recorded_verdict_is_written_for_the_pipeline(tmp_path, tools, monkeypatch):
    assert sdrf_provenance.main(review_args(tmp_path, "annotate")) == 0
    assert (tmp_path / "work" / "recorded_verdict.txt").read_text() == "PASS\n"
    # A PASS report that sdrf-tools refuses is recorded, and so routed, as a FAIL
    assert not (tmp_path / "work" / "recorded_refusal.txt").exists()
    monkeypatch.setenv("FAKE_REFUSE_REPORT", "1")
    assert sdrf_provenance.main(review_args(tmp_path, "annotate")) == 0
    assert (tmp_path / "work" / "recorded_verdict.txt").read_text() == "FAIL\n"
    # ... and the reason goes to the revise agent
    assert (tmp_path / "work" / "recorded_refusal.txt").read_text() == "report.json is not a valid review report: verdict must be one of PASS, FAIL\n"
    # No record, no recorded verdict: the pipeline goes by the report
    monkeypatch.setenv("FAKE_REFUSE_STEP", "annotate")
    assert sdrf_provenance.main(review_args(tmp_path, "annotate")) == 1
    assert not (tmp_path / "work" / "recorded_verdict.txt").exists()
    assert not (tmp_path / "work" / "recorded_refusal.txt").exists()


def fake_tools(tmp_path, monkeypatch, body):
    bin_dir = tmp_path / "fake-sdrf-tools"
    bin_dir.mkdir(exist_ok=True)
    fake = bin_dir / "sdrf-tools"
    fake.write_text(f"#!/bin/sh\n{body}\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", str(bin_dir))


def test_supported_tells_a_missing_provenance_command_from_a_broken_one(tmp_path, monkeypatch, capsys):
    fake_tools(tmp_path, monkeypatch, "echo usage; exit 0")
    assert sdrf_provenance.main(["supported"]) == 0
    fake_tools(tmp_path, monkeypatch, "echo \"python -m tools: error: argument command: invalid choice: 'provenance' (choose from check, fix)\" >&2; exit 2")
    assert sdrf_provenance.main(["supported"]) == 3
    fake_tools(tmp_path, monkeypatch, "echo 'ModuleNotFoundError: No module named jsonschema' >&2; exit 1")
    assert sdrf_provenance.main(["supported"]) == 1
    assert "jsonschema" in capsys.readouterr().err
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    assert sdrf_provenance.main(["supported"]) == 1
    assert "does not run" in capsys.readouterr().err


def test_import_is_written_by_the_pipeline_as_maintainer(tmp_path, tools):
    assert sdrf_provenance.main(review_args(tmp_path, "import")) == 0
    first = tools()[0]
    assert option(first, "--step") == "import"
    assert (option(first, "--actor-kind"), option(first, "--actor-name"), option(first, "--role")) == ("pipeline", "sdrf-agentic-annotator", "maintainer")
    assert "--model" not in first


def test_only_revise_continues_an_earlier_record(tmp_path, tools, capsys):
    earlier = write(tmp_path / "ref" / "PXD1.provenance.json", json.dumps({"entries": [{"index": 0, "step": "annotate"}]}))
    assert sdrf_provenance.main(review_args(tmp_path, "import", "--record", str(earlier))) == 1
    assert tools() == []
    assert not (tmp_path / "work" / "PXD1.provenance.json").exists()
    assert "only with --step revise or refine" in capsys.readouterr().err


def test_refine_imports_the_baseline_under_the_sdrf_name_then_annotates(tmp_path, tools):
    baseline = write(tmp_path / "base" / "PXD1.baseline.sdrf.tsv", SDRF.replace("homo sapiens", "mus musculus"))
    assert sdrf_provenance.main(review_args(tmp_path, "refine", "--baseline", str(baseline))) == 0
    imported, annotate, review = tools()
    assert option(imported, "--step") == "import" and imported[2].endswith("/PXD1.sdrf.tsv")
    assert option(imported, "--dataset") == "PXD1"
    assert option(annotate, "--step") == "annotate" and option(annotate, "--diff-from") == imported[2]
    assert option(review, "--step") == "review"


def test_revise_addresses_every_finding_of_the_last_review_without_a_resolution(tmp_path, tools):
    earlier = write(tmp_path / "earlier" / "PXD1.provenance.json", json.dumps({"entries": [
        {"index": 0, "step": "annotate"},
        {"index": 1, "step": "review", "actor": REVIEW_ACTOR, "review": {"findings": [{"severity": "blocker"}, {"severity": "important"}, {"severity": "minor"}]}},
    ]}))
    previous = write(tmp_path / "previous" / "PXD1.sdrf.tsv", SDRF)
    args = review_args(tmp_path, "revise", "--record", str(earlier), "--previous", str(previous))
    assert sdrf_provenance.main(args) == 0
    revise, review = tools()
    assert option(revise, "--step") == "revise"
    assert (option(revise, "--actor-name"), option(revise, "--role"), option(revise, "--model")) == ("sdrf-annotate", "producer", "google/model-a")
    assert option(revise, "--diff-from") == str(previous)
    assert revise[revise.index("--addresses") + 1:revise.index("--addresses") + 4] == ["1:0", "1:1", "1:2"]
    assert not any("=" in a for a in revise if ":" in a and a[0].isdigit())
    assert option(review, "--step") == "review"
    # The earlier record is another task's file: it is copied, never written through
    assert len(json.loads(earlier.read_text())["entries"]) == 2


REVIEW_ACTOR = {"kind": "agent", "name": "sdrf-adversarial-review", "version": "0.1.0dev"}


def unchanged_record(tmp_path, *reviews):
    """An earlier record whose content is SDRF, the SDRF review_args reviews, ending with REVIEWS."""
    done = sdrf_provenance.digest(write(tmp_path / "x" / "PXD1.sdrf.tsv", SDRF))
    entries = [{"index": 0, "step": "annotate", "sha256_after": done}]
    for findings in reviews:
        entries.append({"index": len(entries), "step": "review", "sha256_after": done, "actor": REVIEW_ACTOR,
                        "review": {"findings": findings}})
    return write(tmp_path / "earlier" / "PXD1.provenance.json", json.dumps({"entries": entries}))


def test_a_revise_that_changed_nothing_gets_no_entry_and_a_pass_addresses_the_findings(tmp_path, tools, capsys):
    earlier = unchanged_record(tmp_path, [{"severity": "blocker", "resolution": "open"}, {"severity": "minor", "resolution": "open"}])
    previous = write(tmp_path / "previous" / "PXD1.sdrf.tsv", SDRF)
    assert sdrf_provenance.main(review_args(tmp_path, "revise", "--record", str(earlier), "--previous", str(previous))) == 0
    (review,) = tools()
    assert option(review, "--step") == "review"
    assert review[review.index("--addresses") + 1:review.index("--addresses") + 3] == ["1:0", "1:1"]
    assert "changed nothing" in option(review, "--note")
    out = capsys.readouterr().out
    assert "the revise changed nothing in the SDRF; no revise entry" in out and "addresses the open findings of entries[1]" in out


def test_a_fail_after_a_revise_that_changed_nothing_leaves_the_findings_open(tmp_path, tools):
    earlier = unchanged_record(tmp_path, [{"severity": "blocker", "resolution": "open"}])
    previous = write(tmp_path / "previous" / "PXD1.sdrf.tsv", SDRF)
    args = review_args(tmp_path, "revise", "--record", str(earlier), "--previous", str(previous), report='{"verdict": "FAIL"}')
    assert sdrf_provenance.main(args) == 0
    (review,) = tools()
    assert option(review, "--step") == "review" and "--addresses" not in review and "--note" not in review


def test_a_revise_addresses_the_findings_of_every_review_since_the_content_changed(tmp_path, tools):
    # Two reviews of the same content: the revise between them changed nothing
    earlier = unchanged_record(tmp_path, [{"severity": "blocker", "resolution": "open"}], [{"severity": "major", "resolution": "open"}])
    previous = write(tmp_path / "previous" / "PXD1.sdrf.tsv", SDRF)
    args = review_args(tmp_path, "revise", "--record", str(earlier), "--previous", str(previous))
    args[args.index("--sdrf") + 1] = str(write(tmp_path / "rev" / "PXD1.sdrf.tsv", SDRF.replace("b\thomo", "c\thomo")))
    assert sdrf_provenance.main(args) == 0
    revise, review = tools()
    assert option(revise, "--step") == "revise"
    assert revise[revise.index("--addresses") + 1:revise.index("--addresses") + 3] == ["1:0", "2:0"]
    assert "--addresses" not in review
    assert option(revise, "--reason-default") == ("note:revise acting on the open review findings 1:0, 2:0; what changed "
                                                  "for which finding is in PXD1.revision.md")


def test_a_refined_sdrf_equal_to_the_baseline_gets_no_annotate_entry(tmp_path, tools, capsys):
    baseline = write(tmp_path / "base" / "PXD1.baseline.sdrf.tsv", SDRF)
    assert sdrf_provenance.main(review_args(tmp_path, "refine", "--baseline", str(baseline))) == 0
    assert [option(c, "--step") for c in tools()] == ["import", "review"]
    assert "the refined SDRF is the existing SDRF unchanged; no annotate entry" in capsys.readouterr().out


def test_revise_without_an_earlier_record_writes_nothing(tmp_path, tools, capsys):
    previous = write(tmp_path / "previous" / "PXD1.sdrf.tsv", SDRF)
    assert sdrf_provenance.main(review_args(tmp_path, "revise", "--previous", str(previous))) == 1
    assert tools() == []
    assert not (tmp_path / "work" / "PXD1.provenance.json").exists()
    assert "no record from the earlier review" in capsys.readouterr().err


def test_refine_continues_a_published_record_that_ends_with_the_baseline(tmp_path, tools):
    baseline = write(tmp_path / "base" / "PXD1.baseline.sdrf.tsv", SDRF.replace("homo sapiens", "mus musculus"))
    published = write(tmp_path / "base" / "PXD1.provenance.json", json.dumps({"entries": [
        {"index": 0, "step": "annotate", "sha256_after": "x"},
        {"index": 1, "step": "stamp", "sha256_after": sdrf_provenance.digest(baseline)},
    ]}))
    assert sdrf_provenance.main(review_args(tmp_path, "refine", "--baseline", str(baseline), "--record", str(published))) == 0
    annotate, review = tools()
    assert option(annotate, "--step") == "annotate" and option(annotate, "--diff-from").endswith("/PXD1.sdrf.tsv")
    assert option(review, "--step") == "review"
    steps = [e["step"] for e in json.loads((tmp_path / "work" / "PXD1.provenance.json").read_text())["entries"]]
    assert steps == ["annotate", "stamp", "annotate", "review"]
    # The published record is another task's file: it is copied, never written through
    assert len(json.loads(published.read_text())["entries"]) == 2


def test_refine_sets_aside_a_published_record_of_other_content(tmp_path, tools, capsys):
    baseline = write(tmp_path / "base" / "PXD1.baseline.sdrf.tsv", SDRF.replace("homo sapiens", "mus musculus"))
    published = write(tmp_path / "base" / "PXD1.provenance.json", json.dumps({"entries": [{"index": 0, "step": "annotate", "sha256_after": "0" * 64}]}))
    assert sdrf_provenance.main(review_args(tmp_path, "refine", "--baseline", str(baseline), "--record", str(published))) == 0
    assert [option(c, "--step") for c in tools()] == ["import", "annotate", "review"]
    assert "does not end with the existing SDRF" in capsys.readouterr().err


def test_a_refused_report_is_recorded_as_a_fail(tmp_path, tools, monkeypatch, capsys):
    monkeypatch.setenv("FAKE_REFUSE_REPORT", "1")
    report = '{"verdict": "pass", "reviewer_context": {"independent": true}, "findings": [{"severity": "Minor", "category": "format", "location": "row 1"}, {"severity": "minor"}]}'
    assert sdrf_provenance.main(review_args(tmp_path, "annotate", report=report)) == 0
    _, refused, review = tools()
    assert "--review-report" in refused
    assert option(review, "--verdict") == "FAIL" and "--independent" in review
    note = option(review, "--note")
    assert "sdrf-tools refused" in note and "verdict must be one of" in note and "own verdict: PASS" in note
    findings = json.loads((tmp_path / "work" / option(review, "--findings")).read_text())
    assert findings == [
        {"severity": "minor", "category": "format", "location": "row 1", "resolution": "open"},
        {"severity": "minor", "category": "unspecified", "location": "unspecified", "resolution": "open"},
    ]
    assert "WARNING" in capsys.readouterr().err


def test_a_refused_report_is_independent_only_if_it_says_so(tmp_path, tools, monkeypatch):
    monkeypatch.setenv("FAKE_REFUSE_REPORT", "1")
    for context in ('', ', "reviewer_context": {"independent": false}'):
        report = '{"verdict": "PASS"' + context + "}"
        assert sdrf_provenance.main(review_args(tmp_path, "annotate", report=report)) == 0
        review = tools()[-1]
        assert option(review, "--verdict") == "FAIL" and "--independent" not in review


@pytest.mark.parametrize("report", [
    '```json\n{"verdict": "PASS", "findings": []}\n```',
    '```json {"verdict": "PASS", "findings": []}```',
])
def test_a_fenced_report_is_unwrapped_and_still_checked(tmp_path, tools, report):
    assert sdrf_provenance.read_report(write(tmp_path / "r.json", report)) == {"verdict": "PASS", "findings": []}
    assert sdrf_provenance.main(review_args(tmp_path, "annotate", report=report)) == 0
    calls = tools()
    assert [option(c, "--step") for c in calls] == ["annotate", "review"]
    assert option(calls[1], "--review-report") == str(tmp_path / "in" / "PXD1.review.json")


def test_a_refused_fenced_report_is_passed_again_unwrapped(tmp_path, tools, monkeypatch):
    monkeypatch.setenv("FAKE_REFUSE_REPORT", "1")
    report = '```json\n{"verdict": "PASS", "findings": []}\n```'
    assert sdrf_provenance.main(review_args(tmp_path, "annotate", report=report)) == 0
    _, first, unwrapped, review = tools()
    assert option(unwrapped, "--review-report") == "review_report.json"
    assert json.loads((tmp_path / "work" / "review_report.json").read_text()) == {"verdict": "PASS", "findings": []}
    assert option(review, "--verdict") == "FAIL"


def test_an_unreadable_report_is_a_fail_without_findings(tmp_path, tools, monkeypatch):
    monkeypatch.setenv("FAKE_REFUSE_REPORT", "1")
    assert sdrf_provenance.main(review_args(tmp_path, "annotate", report="not json")) == 0
    review = tools()[-1]
    assert option(review, "--verdict") == "FAIL" and "own verdict: unreadable" in option(review, "--note")
    assert json.loads((tmp_path / "work" / option(review, "--findings")).read_text()) == []


def test_a_refused_entry_leaves_no_record(tmp_path, tools, monkeypatch, capsys):
    monkeypatch.setenv("FAKE_REFUSE_STEP", "annotate")
    assert sdrf_provenance.main(review_args(tmp_path, "annotate")) == 1
    assert not (tmp_path / "work" / "PXD1.provenance.json").exists()
    assert "the entry would make the record invalid" in capsys.readouterr().err


def test_the_stamp_entry_names_the_changed_columns(tmp_path, tools):
    before = write(tmp_path / "work" / "reviewed.sdrf.tsv", SDRF)
    after = write(tmp_path / "work" / "PXD1.sdrf.tsv", SDRF.replace("manual curation", "NT=sdrf-agentic-annotator;VV=v1"))
    write(tmp_path / "work" / "PXD1.provenance.json", json.dumps({"entries": [{"index": 0, "step": "review"}]}))
    args = ["stamp", "PXD1", "--before", str(before), "--sdrf", str(after), "--manifest", "PXD1.evidence.json", "--version", "1"]
    assert sdrf_provenance.main(args) == 0
    (stamp,) = tools()
    assert option(stamp, "--step") == "stamp"
    assert (option(stamp, "--actor-kind"), option(stamp, "--actor-name"), option(stamp, "--role")) == ("pipeline", "sdrf-agentic-annotator", "maintainer")
    assert stamp[stamp.index("--columns") + 1] == "comment[sdrf annotation tool]"
    assert option(stamp, "--cells-changed") == "2" and option(stamp, "--diff-from") == str(before)


def test_a_stamp_that_changed_nothing_gets_no_entry(tmp_path, tools):
    same = write(tmp_path / "work" / "PXD1.sdrf.tsv", SDRF)
    args = ["stamp", "PXD1", "--before", str(same), "--sdrf", str(same), "--manifest", "m.json", "--version", "1"]
    assert sdrf_provenance.main(args) == 0
    assert tools() == []


# --- the real command (sdrf-skills with bigbio/sdrf-skills#244) -----------------------------------

CHECKS = ["spec_compliance", "ontology_integrity", "source_evidence", "file_mapping", "design_consistency", "omission_safety", "deterministic_validation"]


def has_provenance():
    tool = shutil.which("sdrf-tools")
    found = tool is not None and subprocess.run([tool, "provenance", "--help"], capture_output=True).returncode == 0
    if not found and os.environ.get("REQUIRE_SDRF_PROVENANCE") == "1":
        # CI installs the pinned sdrf-skills, so a missing command there is an error, not a reason to skip
        raise RuntimeError("REQUIRE_SDRF_PROVENANCE=1 but the sdrf-tools on PATH has no provenance command")
    return found


def report(sdrf, verdict, findings=()):
    return json.dumps({
        "schema_version": 1, "artifact": sdrf.name, "verdict": verdict, "summary": "s",
        "artifact_sha256": hashlib.sha256(sdrf.read_bytes().replace(b"\r\n", b"\n")).hexdigest(),
        "reviewer_context": {"independent": True, "context": "a separate pipeline task"},
        "checks": {c: {"status": "pass", "evidence": "e"} for c in CHECKS}, "findings": list(findings),
    })


@pytest.mark.skipif(not has_provenance(), reason="the sdrf-tools on PATH has no provenance command")
def test_annotate_revise_and_stamp_pass_the_provenance_check(tmp_path, monkeypatch):
    manifest = json.dumps({"schema_version": 1, "artifact": "PXD1.sdrf.tsv", "dataset": "PXD1",
                           "sources": [{"id": "pride", "kind": "repository", "location": "https://www.ebi.ac.uk/pride"}],
                           "claims": [{"location": "characteristics[organism]", "value": "homo sapiens", "source_ids": ["pride"], "evidence": "record"}]})
    common = ["--producer-model", "m-a", "--reviewer-model", "m-b", "--version", "0.1.0dev"]
    finding = {"severity": "blocker", "category": "sample_assignment", "location": "row 2", "message": "m", "evidence": "e"}
    # Round 0: the annotate task's files and a failing review
    first = write(tmp_path / "annotate" / "PXD1.sdrf.tsv", SDRF)
    write(tmp_path / "annotate" / "PXD1.evidence.json", manifest)
    write(tmp_path / "annotate" / "PXD1.review.json", report(first, "FAIL", [finding]))
    monkeypatch.chdir(write(tmp_path / "p0" / "x", "").parent)
    assert sdrf_provenance.main(["review", "PXD1", "--step", "annotate", "--sdrf", str(first), "--manifest", str(tmp_path / "annotate" / "PXD1.evidence.json"),
                                 "--review", str(tmp_path / "annotate" / "PXD1.review.json"), *common]) == 0
    # Round 1: the revised SDRF passes
    revised = write(tmp_path / "revised" / "PXD1.sdrf.tsv", SDRF.replace("b\thomo", "c\thomo"))
    write(tmp_path / "revised" / "PXD1.evidence.json", manifest)
    write(tmp_path / "revised" / "PXD1.review.json", report(revised, "PASS"))
    monkeypatch.chdir(write(tmp_path / "p1" / "x", "").parent)
    assert sdrf_provenance.main(["review", "PXD1", "--step", "revise", "--sdrf", str(revised), "--manifest", str(tmp_path / "revised" / "PXD1.evidence.json"),
                                 "--review", str(tmp_path / "revised" / "PXD1.review.json"), "--record", str(tmp_path / "p0" / "PXD1.provenance.json"),
                                 "--previous", str(first), *common]) == 0
    # The stamp, in its own task directory
    stamp = tmp_path / "stamp"
    monkeypatch.chdir(write(stamp / "reviewed.sdrf.tsv", revised.read_text()).parent)
    shutil.copy(tmp_path / "p1" / "PXD1.provenance.json", stamp / "PXD1.provenance.json")
    shutil.copy(tmp_path / "revised" / "PXD1.evidence.json", stamp / "PXD1.evidence.json")
    write(stamp / "PXD1.sdrf.tsv", revised.read_text().replace("a\thomo", "PXD1-Sample-1\thomo").replace("manual curation", "NT=sdrf-agentic-annotator;VV=v0.1.0dev"))
    assert sdrf_provenance.main(["stamp", "PXD1", "--before", "reviewed.sdrf.tsv", "--sdrf", "PXD1.sdrf.tsv", "--manifest", "PXD1.evidence.json", "--version", "0.1.0dev"]) == 0
    check = subprocess.run(["sdrf-tools", "provenance", "check", "PXD1.sdrf.tsv", "--require-review", "--evidence", "PXD1.evidence.json", "--json"],
                           capture_output=True, text=True)
    assert check.returncode == 0, check.stdout + check.stderr
    help_text = subprocess.run(["sdrf-tools", "provenance", "check", "--help"], capture_output=True, text=True).stdout
    if "--require-reasons" in help_text:  # sdrf-skills#265 and later: the revise entry's reason satisfies it
        strict = subprocess.run(["sdrf-tools", "provenance", "check", "PXD1.sdrf.tsv", "--require-review", "--require-reasons",
                                 "--evidence", "PXD1.evidence.json", "--json"], capture_output=True, text=True)
        assert strict.returncode == 0, strict.stdout + strict.stderr
    record = json.loads((stamp / "PXD1.provenance.json").read_text())
    assert [e["step"] for e in record["entries"]] == ["annotate", "review", "revise", "review", "stamp"]
    assert record["entries"][2]["changes"]["reason"]["note"].startswith("revise acting on the open review findings 1:0")
    assert record["entries"][2]["addresses"] == [{"entry": 1, "finding": 0}]
    assert record["entries"][4]["changes"]["columns"] == ["source name", "comment[sdrf annotation tool]"]


MANIFEST = json.dumps({"schema_version": 1, "artifact": "PXD1.sdrf.tsv", "dataset": "PXD1",
                       "sources": [{"id": "pride", "kind": "repository", "location": "https://www.ebi.ac.uk/pride"}],
                       "claims": [{"location": "characteristics[organism]", "value": "homo sapiens", "source_ids": ["pride"], "evidence": "record"}]})


@pytest.mark.skipif(not has_provenance(), reason="the sdrf-tools on PATH has no provenance command")
@pytest.mark.parametrize("change", ["artifact_sha256", "independent"])
def test_a_refused_pass_report_fails_the_provenance_check(tmp_path, monkeypatch, change):
    sdrf = write(tmp_path / "in" / "PXD1.sdrf.tsv", SDRF)
    write(tmp_path / "in" / "PXD1.evidence.json", MANIFEST)
    body = json.loads(report(sdrf, "PASS"))
    if change == "artifact_sha256":
        body["artifact_sha256"] = "0" * 64
    else:
        body["reviewer_context"]["independent"] = False
    write(tmp_path / "in" / "PXD1.review.json", json.dumps(body))
    monkeypatch.chdir(write(tmp_path / "work" / "x", "").parent)
    assert sdrf_provenance.main(["review", "PXD1", "--step", "annotate", "--sdrf", str(sdrf), "--manifest", str(tmp_path / "in" / "PXD1.evidence.json"),
                                 "--review", str(tmp_path / "in" / "PXD1.review.json"), "--producer-model", "m-a", "--reviewer-model", "m-b", "--version", "1"]) == 0
    entry = json.loads((tmp_path / "work" / "PXD1.provenance.json").read_text())["entries"][1]
    assert entry["review"]["verdict"] == "FAIL"
    assert entry["review"]["independent"] is (change == "artifact_sha256")
    check = subprocess.run(["sdrf-tools", "provenance", "check", str(sdrf), "--record", "PXD1.provenance.json", "--require-review",
                            "--evidence", str(tmp_path / "in" / "PXD1.evidence.json")], capture_output=True, text=True)
    assert check.returncode != 0


@pytest.mark.skipif(not has_provenance(), reason="the sdrf-tools on PATH has no provenance command")
def test_refine_of_a_published_record_passes_the_check_with_the_base_record(tmp_path, monkeypatch):
    # The published dataset: an SDRF with its record
    pub = tmp_path / "pub"
    published = write(pub / "PXD1.sdrf.tsv", SDRF)
    write(pub / "PXD1.evidence.json", MANIFEST)
    write(pub / "PXD1.review.json", report(published, "PASS"))
    monkeypatch.chdir(pub)
    assert sdrf_provenance.main(["review", "PXD1", "--step", "annotate", "--sdrf", "PXD1.sdrf.tsv", "--manifest", "PXD1.evidence.json",
                                 "--review", "PXD1.review.json", "--producer-model", "m-a", "--reviewer-model", "m-b", "--version", "1"]) == 0
    # Refine mode: the frozen baseline, the refined SDRF and its passing review
    baseline = write(tmp_path / "base" / "PXD1.baseline.sdrf.tsv", SDRF)
    refined = write(tmp_path / "refined" / "PXD1.sdrf.tsv", SDRF.replace("b\thomo", "c\thomo"))
    write(tmp_path / "refined" / "PXD1.evidence.json", MANIFEST)
    write(tmp_path / "refined" / "PXD1.review.json", report(refined, "PASS"))
    monkeypatch.chdir(write(tmp_path / "work" / "x", "").parent)
    assert sdrf_provenance.main(["review", "PXD1", "--step", "refine", "--sdrf", str(refined), "--manifest", str(tmp_path / "refined" / "PXD1.evidence.json"),
                                 "--review", str(tmp_path / "refined" / "PXD1.review.json"), "--record", str(pub / "PXD1.provenance.json"),
                                 "--baseline", str(baseline), "--producer-model", "m-a", "--reviewer-model", "m-b", "--version", "1"]) == 0
    record = json.loads((tmp_path / "work" / "PXD1.provenance.json").read_text())
    assert [e["step"] for e in record["entries"]] == ["annotate", "review", "annotate", "review"]
    check = subprocess.run(["sdrf-tools", "provenance", "check", str(refined), "--record", "PXD1.provenance.json", "--require-review",
                            "--evidence", str(tmp_path / "refined" / "PXD1.evidence.json"), "--base-sdrf", str(published),
                            "--base-record", str(pub / "PXD1.provenance.json")], capture_output=True, text=True)
    assert check.returncode == 0, check.stdout + check.stderr


def run_round(tmp_path, monkeypatch, name, text, verdict, *extra, step="revise", findings=()):
    """One review round of the pipeline in task directory p_NAME: the SDRF in NAME/, its review, the record."""
    sdrf = write(tmp_path / name / "PXD1.sdrf.tsv", text)
    write(tmp_path / name / "PXD1.evidence.json", MANIFEST)
    write(tmp_path / name / "PXD1.review.json", report(sdrf, verdict, findings))
    monkeypatch.chdir(write(tmp_path / f"p_{name}" / "x", "").parent)
    assert sdrf_provenance.main(["review", "PXD1", "--step", step, "--sdrf", str(sdrf), "--manifest", str(tmp_path / name / "PXD1.evidence.json"),
                                 "--review", str(tmp_path / name / "PXD1.review.json"), *extra,
                                 "--producer-model", "m-a", "--reviewer-model", "m-b", "--version", "0.1.0dev"]) == 0
    return sdrf, tmp_path / f"p_{name}" / "PXD1.provenance.json"


def stamp_and_check(tmp_path, monkeypatch, reviewed, record, *extra):
    stamp = tmp_path / "stamp"
    monkeypatch.chdir(write(stamp / "reviewed.sdrf.tsv", reviewed.read_text()).parent)
    shutil.copy(record, stamp / "PXD1.provenance.json")
    write(stamp / "PXD1.evidence.json", MANIFEST)
    write(stamp / "PXD1.sdrf.tsv", reviewed.read_text().replace("manual curation", "NT=sdrf-agentic-annotator;VV=v0.1.0dev"))
    assert sdrf_provenance.main(["stamp", "PXD1", "--before", "reviewed.sdrf.tsv", "--sdrf", "PXD1.sdrf.tsv", "--manifest", "PXD1.evidence.json", "--version", "0.1.0dev"]) == 0
    check = subprocess.run(["sdrf-tools", "provenance", "check", "PXD1.sdrf.tsv", "--require-review", "--evidence", "PXD1.evidence.json", *extra],
                           capture_output=True, text=True)
    assert check.returncode == 0, check.stdout + check.stderr
    return json.loads((stamp / "PXD1.provenance.json").read_text())["entries"]


BLOCKER = {"severity": "blocker", "category": "sample_assignment", "location": "row 2", "message": "m", "evidence": "e"}


@pytest.mark.skipif(not has_provenance(), reason="the sdrf-tools on PATH has no provenance command")
def test_a_revise_that_changed_nothing_then_a_pass_passes_the_check(tmp_path, monkeypatch):
    first, r0 = run_round(tmp_path, monkeypatch, "annotate", SDRF, "FAIL", step="annotate", findings=[BLOCKER])
    same, r1 = run_round(tmp_path, monkeypatch, "revised", SDRF, "PASS", "--record", str(r0), "--previous", str(first))
    entries = stamp_and_check(tmp_path, monkeypatch, same, r1)
    assert [e["step"] for e in entries] == ["annotate", "review", "review", "stamp"]
    assert entries[2]["addresses"] == [{"entry": 1, "finding": 0}] and entries[2]["review"]["verdict"] == "PASS"


@pytest.mark.skipif(not has_provenance(), reason="the sdrf-tools on PATH has no provenance command")
def test_a_revise_that_changed_nothing_then_a_fail_then_a_revise_passes_the_check(tmp_path, monkeypatch):
    first, r0 = run_round(tmp_path, monkeypatch, "annotate", SDRF, "FAIL", step="annotate", findings=[BLOCKER])
    same, r1 = run_round(tmp_path, monkeypatch, "revised", SDRF, "FAIL", "--record", str(r0), "--previous", str(first), findings=[BLOCKER])
    assert [e["step"] for e in json.loads(r1.read_text())["entries"]] == ["annotate", "review", "review"]
    second, r2 = run_round(tmp_path, monkeypatch, "revised_again", SDRF.replace("b\thomo", "c\thomo"), "PASS", "--record", str(r1), "--previous", str(same))
    entries = stamp_and_check(tmp_path, monkeypatch, second, r2)
    assert [e["step"] for e in entries] == ["annotate", "review", "review", "revise", "review", "stamp"]
    assert entries[3]["addresses"] == [{"entry": 1, "finding": 0}, {"entry": 2, "finding": 0}]


@pytest.mark.skipif(not has_provenance(), reason="the sdrf-tools on PATH has no provenance command")
@pytest.mark.parametrize("published", [False, True])
def test_a_refined_sdrf_equal_to_the_baseline_passes_the_check(tmp_path, monkeypatch, published):
    pub = None
    if published:
        _, pub = run_round(tmp_path, monkeypatch, "pub", SDRF, "PASS", step="annotate")
    baseline = write(tmp_path / "base" / "PXD1.baseline.sdrf.tsv", SDRF)
    refined, record = run_round(tmp_path, monkeypatch, "refined", SDRF, "PASS", "--baseline", str(baseline),
                                *(["--record", str(pub)] if pub else []), step="refine")
    base = ["--base-sdrf", str(baseline), *(["--base-record", str(pub)] if pub else [])]
    entries = stamp_and_check(tmp_path, monkeypatch, refined, record, *base)
    assert [e["step"] for e in entries] == (["annotate", "review"] if published else ["import"]) + ["review", "stamp"]


@pytest.mark.skipif(not has_provenance(), reason="the sdrf-tools on PATH has no provenance command")
def test_an_sdrf_with_cr_line_endings_turned_into_lf_passes_the_provenance_check(tmp_path, monkeypatch):
    # An sdrf-tools before sdrf-skills sha-16421b6 folds only CRLF: it cannot diff an SDRF whose rows end in a lone CR, so the pipeline turns
    # such an SDRF into LF before its first review (SDRF_LINE_ENDINGS), and every digest is of the LF content
    agent = write(tmp_path / "annotate" / "PXD1.sdrf.tsv", "")
    agent.write_bytes(SDRF.replace("\n", "\r").encode())
    sdrf = tmp_path / "lf" / "PXD1.sdrf.tsv"
    sdrf.parent.mkdir()
    assert sdrf_provenance.main(["line-endings", str(agent), str(sdrf)]) == 0
    assert sdrf.read_text() == SDRF
    write(tmp_path / "lf" / "PXD1.evidence.json", MANIFEST)
    write(tmp_path / "lf" / "PXD1.review.json", report(sdrf, "PASS"))
    monkeypatch.chdir(write(tmp_path / "p0" / "x", "").parent)
    assert sdrf_provenance.main(["review", "PXD1", "--step", "annotate", "--sdrf", str(sdrf), "--manifest", str(tmp_path / "lf" / "PXD1.evidence.json"),
                                 "--review", str(tmp_path / "lf" / "PXD1.review.json"), "--producer-model", "m-a", "--reviewer-model", "m-b", "--version", "1"]) == 0
    assert (tmp_path / "p0" / "recorded_verdict.txt").read_text() == "PASS\n"
    # The stamp step: bin/sdrf_stamp.py, then the stamp entry with --diff-from the reviewed SDRF
    stamp = tmp_path / "stamp"
    monkeypatch.chdir(write(stamp / "reviewed.sdrf.tsv", sdrf.read_text()).parent)
    shutil.copy(tmp_path / "p0" / "PXD1.provenance.json", stamp / "PXD1.provenance.json")
    shutil.copy(tmp_path / "lf" / "PXD1.evidence.json", stamp / "PXD1.evidence.json")
    script = os.path.join(os.path.dirname(sdrf_provenance.__file__), "sdrf_stamp.py")
    subprocess.run([sys.executable, script, "reviewed.sdrf.tsv", "PXD1.sdrf.tsv", "1", "PXD1", "names.tsv"], check=True)
    assert sdrf_provenance.main(["stamp", "PXD1", "--before", "reviewed.sdrf.tsv", "--sdrf", "PXD1.sdrf.tsv", "--manifest", "PXD1.evidence.json", "--version", "1"]) == 0
    check = subprocess.run(["sdrf-tools", "provenance", "check", "PXD1.sdrf.tsv", "--require-review", "--evidence", "PXD1.evidence.json"],
                           capture_output=True, text=True)
    assert check.returncode == 0 and ": OK" in check.stdout, check.stdout + check.stderr


@pytest.mark.skipif(not has_provenance(), reason="the sdrf-tools on PATH has no provenance command")
@pytest.mark.parametrize("blank", ["\n", "\r\n\r\n"])
def test_a_stamp_that_changes_no_cell_keeps_the_reviewed_bytes_and_passes_the_check(tmp_path, monkeypatch, blank):
    # An SDRF that is already stamped (a refined SDRF of this pipeline, say), with blank lines: the stamp changes no
    # cell, so it appends no entry, and the file must keep the bytes whose digest the record ends with
    stamped = SDRF.replace("a\thomo", "PXD1-Sample-1\thomo").replace("b\thomo", "PXD1-Sample-2\thomo").replace("manual curation", "NT=sdrf-agentic-annotator;VV=v1")
    lines = stamped.splitlines(keepends=True)
    text = lines[0] + lines[1] + blank + lines[2] + blank
    sdrf = tmp_path / "annotate" / "PXD1.sdrf.tsv"
    sdrf.parent.mkdir()
    sdrf.write_bytes(text.encode())
    write(tmp_path / "annotate" / "PXD1.evidence.json", MANIFEST)
    write(tmp_path / "annotate" / "PXD1.review.json", report(sdrf, "PASS"))
    monkeypatch.chdir(write(tmp_path / "p0" / "x", "").parent)
    assert sdrf_provenance.main(["review", "PXD1", "--step", "annotate", "--sdrf", str(sdrf), "--manifest", str(tmp_path / "annotate" / "PXD1.evidence.json"),
                                 "--review", str(tmp_path / "annotate" / "PXD1.review.json"), "--producer-model", "m-a", "--reviewer-model", "m-b", "--version", "1"]) == 0
    record = tmp_path / "p0" / "PXD1.provenance.json"
    stamp = tmp_path / "stamp"
    stamp.mkdir()
    monkeypatch.chdir(stamp)
    shutil.copy(sdrf, "reviewed.sdrf.tsv")
    shutil.copy(record, "PXD1.provenance.json")
    write(stamp / "PXD1.evidence.json", MANIFEST)
    script = os.path.join(os.path.dirname(sdrf_provenance.__file__), "sdrf_stamp.py")
    subprocess.run([sys.executable, script, "reviewed.sdrf.tsv", "PXD1.sdrf.tsv", "1", "PXD1", "names.tsv"], check=True)
    assert sdrf_provenance.main(["stamp", "PXD1", "--before", "reviewed.sdrf.tsv", "--sdrf", "PXD1.sdrf.tsv", "--manifest", "PXD1.evidence.json", "--version", "1"]) == 0
    check = subprocess.run(["sdrf-tools", "provenance", "check", "PXD1.sdrf.tsv", "--require-review", "--evidence", "PXD1.evidence.json"],
                           capture_output=True, text=True)
    assert check.returncode == 0 and ": OK" in check.stdout, check.stdout + check.stderr
    assert (stamp / "PXD1.sdrf.tsv").read_bytes() == text.encode()


@pytest.mark.parametrize("bound", ["original", "lf", "other"])
def test_line_endings_moves_a_manifest_bound_to_the_original_to_the_lf_copy(tmp_path, capsys, bound):
    src = tmp_path / "in" / "PXD1.sdrf.tsv"
    src.parent.mkdir()
    src.write_bytes(SDRF.replace("\n", "\r").encode())
    dst = tmp_path / "PXD1.sdrf.tsv"
    old = hashlib.sha256(src.read_bytes()).hexdigest()
    new = hashlib.sha256(SDRF.encode()).hexdigest()
    sha = {"original": old, "lf": new, "other": "0" * 64}[bound]
    manifest = write(tmp_path / "in" / "PXD1.evidence.json", '{\n    "artifact_sha256":  "' + sha + '",\n    "claims": []\n}\n')
    out = tmp_path / "lf" / "PXD1.evidence.json"
    out.parent.mkdir()
    assert sdrf_provenance.main(["line-endings", str(src), str(dst), "--manifest", str(manifest), "--manifest-out", str(out)]) == 0
    assert dst.read_text() == SDRF
    if bound == "original":
        # Only the digest's characters change
        assert out.read_text() == manifest.read_text().replace(old, new)
    else:
        assert not out.exists()


@pytest.mark.skipif(not has_provenance(), reason="the sdrf-tools on PATH has no provenance command")
def test_a_manifest_bound_to_a_cr_sdrf_is_moved_to_the_lf_copy_and_passes_the_check(tmp_path, monkeypatch):
    agent = tmp_path / "annotate" / "PXD1.sdrf.tsv"
    agent.parent.mkdir()
    agent.write_bytes(SDRF.replace("\n", "\r").encode())
    bound = subprocess.run(["sdrf-tools", "digest", str(agent)], capture_output=True, text=True, check=True).stdout.split()[0]
    manifest = write(tmp_path / "annotate" / "PXD1.evidence.json", json.dumps({**json.loads(MANIFEST), "artifact_sha256": bound}, indent=2))
    sdrf = tmp_path / "lf" / "PXD1.sdrf.tsv"
    sdrf.parent.mkdir()
    moved = tmp_path / "lf_manifest" / "PXD1.evidence.json"
    moved.parent.mkdir()
    assert sdrf_provenance.main(["line-endings", str(agent), str(sdrf), "--manifest", str(manifest), "--manifest-out", str(moved)]) == 0
    # With an sdrf-tools that folds a lone CR too (bigbio/sdrf-skills#247) both digests agree and nothing is moved
    current = moved if moved.exists() else manifest
    write(tmp_path / "lf" / "PXD1.review.json", report(sdrf, "PASS"))
    monkeypatch.chdir(write(tmp_path / "p0" / "x", "").parent)
    assert sdrf_provenance.main(["review", "PXD1", "--step", "annotate", "--sdrf", str(sdrf), "--manifest", str(current),
                                 "--review", str(tmp_path / "lf" / "PXD1.review.json"), "--producer-model", "m-a", "--reviewer-model", "m-b", "--version", "1"]) == 0
    check = subprocess.run(["sdrf-tools", "provenance", "check", str(sdrf), "--record", "PXD1.provenance.json", "--require-review", "--evidence", str(current)],
                           capture_output=True, text=True)
    assert check.returncode == 0 and ": OK" in check.stdout, check.stdout + check.stderr
