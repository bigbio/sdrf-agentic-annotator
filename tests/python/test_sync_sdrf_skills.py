""".github/scripts/sync_sdrf_skills.py: move the runner image and the vendored skills to a new sdrf-skills commit.

Run with:
    python -m pytest tests/python/test_sync_sdrf_skills.py
"""
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / ".github" / "scripts"))
import sync_sdrf_skills as sync  # noqa: E402

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git (merge-file)")


def tree(root, files):
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return root


def read(root):
    return {str(p.relative_to(root)): p.read_text() for p in sorted(root.rglob("*")) if p.is_file()}


def test_a_local_addition_is_kept_and_the_upstream_change_taken(tmp_path):
    base = tree(tmp_path / "base", {"SKILL.md": "a\nb\nc\nd\ne\n", "ref.md": "old\n"})
    ours = tree(tmp_path / "ours", {"SKILL.md": "a\nb\nc\nd\ne\nlocal line\n", "ref.md": "old\n"})
    theirs = tree(tmp_path / "theirs", {"SKILL.md": "a changed\nb\nc\nd\ne\n", "ref.md": "new\n"})
    assert sync.merge_tree(base, ours, theirs) == []
    assert read(ours) == {"SKILL.md": "a changed\nb\nc\nd\ne\nlocal line\n", "ref.md": "new\n"}


def test_files_added_and_removed_upstream_follow_upstream(tmp_path):
    base = tree(tmp_path / "base", {"gone.md": "x\n", "keep.md": "k\n"})
    ours = tree(tmp_path / "ours", {"gone.md": "x\n", "keep.md": "k\n", "pipeline-only.md": "p\n"})
    theirs = tree(tmp_path / "theirs", {"keep.md": "k\n", "references/new.md": "n\n"})
    assert sync.merge_tree(base, ours, theirs) == []
    assert read(ours) == {"keep.md": "k\n", "pipeline-only.md": "p\n", "references/new.md": "n\n"}


def test_a_line_changed_on_both_sides_is_a_conflict_and_nothing_is_written(tmp_path):
    base = tree(tmp_path / "base", {"SKILL.md": "a\nb\n"})
    ours = tree(tmp_path / "ours", {"SKILL.md": "a local\nb\n"})
    theirs = tree(tmp_path / "theirs", {"SKILL.md": "a upstream\nb\n"})
    assert sync.merge_tree(base, ours, theirs) == ["SKILL.md"]
    assert read(ours) == {"SKILL.md": "a local\nb\n"}


def test_the_dockerfile_tag_is_read_and_bumped(tmp_path):
    f = tmp_path / "Dockerfile"
    f.write_text("ARG SDRF_SKILLS_IMAGE=ghcr.io/bigbio/sdrf-skills:sha-324ff7c\nFROM ${SDRF_SKILLS_IMAGE} AS sdrf-skills\n")
    assert sync.dockerfile_sha(f) == "324ff7c"
    sync.bump_dockerfile(f, "86ad5c6")
    assert sync.dockerfile_sha(f) == "86ad5c6"
    assert f.read_text().endswith("FROM ${SDRF_SKILLS_IMAGE} AS sdrf-skills\n")


def test_the_changelog_line_goes_first_under_changed_of_the_unreleased_version(tmp_path):
    f = tmp_path / "CHANGELOG.md"
    f.write_text("# Changelog\n\n## v0.1.0dev - [unreleased]\n\n### `Added`\n\n- a\n\n### `Changed`\n\n- b\n\n## v0.0.1\n\n### `Changed`\n\n- old\n")
    sync.add_changelog_line(f, "- new line")
    text = f.read_text()
    assert "### `Changed`\n\n- new line\n- b\n" in text
    assert text.count("- new line") == 1
