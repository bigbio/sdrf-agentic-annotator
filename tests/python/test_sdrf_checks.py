import hashlib

import sdrf_checks


SDRF = (
    "source name\tcharacteristics[organism]\tassay name\tcomment[sdrf template]\tcomment[sdrf template]\n"
    "s1\thomo sapiens\trun1\tNT=ms-proteomics;VV=v1.1.0\tNT=human;VV=v1.1.0\n"
    "s2\thomo sapiens\trun2\tNT=ms-proteomics;VV=v1.1.0\tNT=human;VV=v1.1.0\n"
)


def write(tmp_path, text=SDRF):
    p = tmp_path / "PXD1.sdrf.tsv"
    p.write_text(text)
    return p


def test_active_templates_from_every_template_column(tmp_path):
    assert sdrf_checks.active_templates(write(tmp_path)) == ["ms-proteomics", "human"]


def test_no_template_column_gives_no_templates(tmp_path):
    assert sdrf_checks.active_templates(write(tmp_path, "source name\tassay name\ns1\trun1\n")) == []


def test_commands_validate_each_template_together(tmp_path):
    cmds = sdrf_checks.commands(write(tmp_path), record=None)
    validate = [c for name, c in cmds if name.startswith("parse_sdrf validate-sdrf")]
    assert validate == [["parse_sdrf", "validate-sdrf", "-s", str(tmp_path / "PXD1.sdrf.tsv"),
                         "-t", "ms-proteomics", "-t", "human", "--use_ols_cache_only"]]
    names = [name for name, _ in cmds]
    assert "sdrf-tools check" in names and "sdrf-tools score" in names and "sdrf-tools structure" in names
    assert not any(n.startswith("sdrf-tools reconcile") for n in names)


def test_reconcile_only_with_a_record(tmp_path):
    rec = tmp_path / "pride.json"
    rec.write_text("{}")
    cmds = dict(sdrf_checks.commands(write(tmp_path), record=rec))
    assert cmds["sdrf-tools reconcile"][-2:] == ["--record", str(rec)]


def test_report_has_hash_and_each_output_and_exit_code(tmp_path):
    p = write(tmp_path)

    def runner(cmd):
        return (1, "boom output") if cmd[1] == "score" else (0, f"ran {cmd[1]}")

    text = sdrf_checks.report(p, record=None, run=runner)
    assert hashlib.sha256(p.read_bytes()).hexdigest() in text
    assert "## sdrf-tools score (exit 1)" in text and "boom output" in text
    assert "## sdrf-tools check (exit 0)" in text and "ran check" in text


def test_a_failing_command_never_raises(tmp_path):
    def runner(cmd):
        raise OSError("not installed")

    text = sdrf_checks.report(write(tmp_path), record=None, run=runner)
    assert "not installed" in text


def test_long_output_is_cut(tmp_path):
    text = sdrf_checks.report(write(tmp_path), record=None, run=lambda cmd: (0, "x" * 50000), limit=1000)
    assert "[cut:" in text
    assert len(text) < 12 * 1500


def test_relative_paths_work_from_the_scratch_folder(tmp_path, monkeypatch):
    write(tmp_path)
    (tmp_path / "pride.json").write_text("{}")
    monkeypatch.chdir(tmp_path)
    for _, cmd in sdrf_checks.commands("PXD1.sdrf.tsv", record="pride.json"):
        paths = [a for a in cmd if a.endswith((".tsv", ".json"))]
        assert paths and all(a.startswith("/") for a in paths), cmd


def test_report_ends_with_the_sample_identity_section(tmp_path):
    text = (
        "source name\tcharacteristics[biological replicate]\tassay name\n"
        "s1\t1\trun1\n"
        "s1\t2\trun2\n"
    )
    out = sdrf_checks.report(write(tmp_path, text), run=lambda cmd: (0, "ok"))
    assert "## Sample identity" in out and "BLOCKER" in out and "s1" in out


def test_report_ends_with_a_labelling_section_and_uses_the_listing(tmp_path, monkeypatch):
    seen = {}

    def fake(sdrf, record=None, params=None):
        seen.update(record=record, params=params)
        return "## Labelling (sdrf_label.py)\n\nBLOCKER: x\n"

    monkeypatch.setattr(sdrf_checks.sdrf_label, "section", fake)
    monkeypatch.setattr(sdrf_checks.sdrf_label, "params_classes", lambda path: {"tmt"})
    text = sdrf_checks.report(write(tmp_path), record=None, run=lambda cmd: (0, "ok"), files="evidence/files.json")
    assert "## Labelling (sdrf_label.py)" in text and seen["params"] == {"tmt"}


def test_report_ends_with_a_design_section(tmp_path, monkeypatch):
    monkeypatch.setattr(sdrf_checks.sdrf_design, "section", lambda sdrf: "## Experimental design (sdrf_design.py)\n\nBLOCKER: y\n")
    text = sdrf_checks.report(write(tmp_path), run=lambda cmd: (0, "ok"))
    assert text.rstrip().endswith("BLOCKER: y")


def test_the_hash_is_of_the_content_with_crlf_folded_to_lf(tmp_path):
    # The review skill compares artifact_sha256 with `sdrf-tools digest`, which folds CRLF (and a lone CR) to LF:
    # a CRLF SDRF that reaches the review unchanged must get that digest here, not the digest of its bytes
    p = tmp_path / "crlf.sdrf.tsv"
    p.write_bytes(b"source name\tcomment[data file]\r\na\ta.raw\r\n")
    text = sdrf_checks.report(p, record=None, run=lambda cmd: (0, ""))
    assert hashlib.sha256(b"source name\tcomment[data file]\na\ta.raw\n").hexdigest() in text
    assert hashlib.sha256(p.read_bytes()).hexdigest() not in text


def test_rules_runs_with_record_and_files_when_the_image_has_it(tmp_path):
    seen = []

    def runner(cmd):
        seen.append(cmd)
        return 0, f"ran {cmd[1]}"

    text = sdrf_checks.report(write(tmp_path), record=str(tmp_path / "pride.json"), run=runner,
                              files=str(tmp_path / "files.json"))
    rules = [c for c in seen if c[1] == "rules" and "--help" not in c]
    assert len(rules) == 1 and "--offline" not in rules[0]
    assert rules[0][rules[0].index("--record") + 1].endswith("pride.json")
    assert rules[0][rules[0].index("--files") + 1].endswith("files.json")
    assert "## sdrf-tools rules (exit 0)" in text


def test_an_image_without_rules_says_so_and_does_not_run_it(tmp_path):
    seen = []

    def runner(cmd):
        seen.append(cmd)
        return (2, "error: argument command: invalid choice: 'rules'") if cmd[1] == "rules" else (0, "ok")

    text = sdrf_checks.report(write(tmp_path), record=None, run=runner)
    assert [c for c in seen if c[1] == "rules"] == [["sdrf-tools", "rules", "--help"]]
    assert "## sdrf-tools rules (not available)" in text and "probe exit 2" in text and "by hand" in text
    assert sdrf_checks.commands(write(tmp_path), rules=True)[-1][1][-1] == "--offline"


def test_a_rules_crash_is_marked_incomplete_not_a_pass(tmp_path):
    def runner(cmd):
        if cmd[1] == "rules" and "--help" not in cmd:
            return 1, "Traceback (most recent call last): boom"
        return 0, "ok"

    text = sdrf_checks.report(write(tmp_path), record=None, run=runner)
    assert "Rules result: INCOMPLETE" in text and "do not waive it" in text


def test_rules_state_survives_the_cap_and_needs_a_rendered_blocker(tmp_path):
    long_crash = "Traceback mentioning BLOCKER in a source line\n" + "x" * 50000

    def runner(cmd):
        if cmd[1] == "rules" and "--help" not in cmd:
            return 1, long_crash
        return 0, "ok"

    text = sdrf_checks.report(write(tmp_path), record=None, run=runner)
    assert "Rules result: INCOMPLETE" in text and "[cut:" in text


def test_rules_with_a_rendered_blocker_is_completed():
    out = "## Curation rules\n\n- **BLOCKER** (organism-part, rows 1-2): cell culture is not an organism part."
    assert "COMPLETED, 1 BLOCKER" in sdrf_checks.rules_state(1, out)
    assert sdrf_checks.rules_state(0, "No finding").startswith("Rules result: COMPLETED, no blocker")


def test_a_failed_probe_that_is_not_invalid_choice_is_incomplete_not_waived(tmp_path):
    def runner(cmd):
        if cmd[1] == "rules":
            raise TimeoutError("probe timed out")
        return 0, "ok"

    text = sdrf_checks.report(write(tmp_path), record=None, run=runner)
    assert "Rules result: INCOMPLETE" in text and "by hand" not in text


def test_report_adds_the_channel_map_source_section_when_given_a_manifest(tmp_path):
    import json
    s = tmp_path / "PXD1.sdrf.tsv"
    s.write_text("source name\tcomment[label]\tcomment[data file]\ns1\tTMT126\ta.raw\ns2\tTMT127N\ta.raw\n")
    m = tmp_path / "PXD1.evidence.json"
    m.write_text(json.dumps({"limitations": ["The channel assignment is inferred from reporter-ion intensities."]}))
    text = sdrf_checks.report(s, run=lambda cmd: (0, "ok"), manifest=m)
    assert "## Channel map source" in text and "BLOCKER" in text
