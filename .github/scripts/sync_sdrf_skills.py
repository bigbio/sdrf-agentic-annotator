#!/usr/bin/env python3
"""Move the runner image and the vendored skills to a new sdrf-skills commit.

usage: sync_sdrf_skills.py --skills-repo DIR --to SHA [--root DIR] [--body FILE]

The pipeline depends on sdrf-skills in two places that must name the same commit:
  - docker/Dockerfile, `ARG SDRF_SKILLS_IMAGE=ghcr.io/bigbio/sdrf-skills:sha-<commit>` (sdrf-tools, templates,
    pattern cards in the runner image);
  - modules/local/*/skills/, copies of the skills the agents load (Nextflow cannot load them from sdrf-skills yet).
The copies carry the pipeline's own additions. Each skill folder is merged three ways, file by file: the skill
at the old commit (base), the pipeline's copy (ours) and the skill at the new commit (theirs), so the pipeline's
additions are kept and upstream changes are taken. A file both sides changed in the same place is a conflict:
nothing is written and the script exits 1 with the conflicting files, for a person to merge.

SKILLS_REPO is a clone of bigbio/sdrf-skills that has both commits. With --body, a pull-request body (the
sdrf-skills commits between the two) is written there. Exits 0 with "up to date" when the Dockerfile already
names the commit.
"""
import argparse
import re
import subprocess
import sys
import tarfile
import tempfile
from io import BytesIO
from pathlib import Path

# (skill in sdrf-skills, its copy in this repository)
SKILLS = (
    ("sdrf-annotate", "modules/local/sdrf_annotate/skills/sdrf-annotate"),
    ("sdrf-adversarial-review", "modules/local/sdrf_review/skills/sdrf-adversarial-review"),
)
TAG = re.compile(r"^(ARG SDRF_SKILLS_IMAGE=\S+:sha-)([0-9a-f]+)$", re.M)


def _files(root):
    return {str(p.relative_to(root)) for p in root.rglob("*") if p.is_file()} if root.exists() else set()


def merge_tree(base, ours, theirs):
    """Merge theirs into ours (in place) against base; returns the conflicting paths (then ours is unchanged)."""
    base, ours, theirs = Path(base), Path(ours), Path(theirs)
    writes, deletes, conflicts = {}, [], []
    for rel in sorted(_files(base) | _files(ours) | _files(theirs)):
        b, o, t = (p / rel for p in (base, ours, theirs))
        bt, ot, tt = (p.read_bytes() if p.is_file() else None for p in (b, o, t))
        if ot == bt:                      # unchanged here: take upstream, including additions and deletions
            if tt is None:
                deletes.append(rel)
            elif tt != ot:
                writes[rel] = tt
        elif tt == bt or tt == ot:        # unchanged upstream, or both made the same change: keep ours
            continue
        elif None in (bt, ot, tt):        # added on both sides, or changed on one and deleted on the other
            conflicts.append(rel)
        else:
            r = subprocess.run(["git", "merge-file", "-p", str(o), str(b), str(t)], capture_output=True)
            if r.returncode != 0:
                conflicts.append(rel)
            else:
                writes[rel] = r.stdout
    if conflicts:
        return conflicts
    for rel, data in writes.items():
        p = ours / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    for rel in deletes:
        (ours / rel).unlink()
    return []


def dockerfile_sha(dockerfile):
    m = TAG.search(Path(dockerfile).read_text())
    if not m:
        sys.exit(f"{dockerfile}: no `ARG SDRF_SKILLS_IMAGE=...:sha-<commit>` line")
    return m.group(2)


def bump_dockerfile(dockerfile, sha):
    p = Path(dockerfile)
    p.write_text(TAG.sub(lambda m: m.group(1) + sha, p.read_text(), count=1))


def add_changelog_line(changelog, line):
    """Put `line` first under the first `### \\`Changed\\`` heading (the unreleased version's)."""
    p = Path(changelog)
    text = p.read_text()
    m = re.search(r"^### `Changed`\n\n", text, re.M)
    if not m:
        sys.exit(f"{changelog}: no ### `Changed` heading")
    p.write_text(text[:m.end()] + line + "\n" + text[m.end():])


def _export(repo, sha, path, dest):
    """The folder `path` of commit `sha` in `repo`, written to dest/path."""
    data = subprocess.run(["git", "-C", str(repo), "archive", sha, path], capture_output=True, check=True).stdout
    with tarfile.open(fileobj=BytesIO(data)) as tf:
        tf.extractall(dest, filter="data")
    return Path(dest) / path


def body(repo, old, new):
    log = subprocess.run(["git", "-C", str(repo), "log", "--no-merges", "--format=- %h %s", f"{old}..{new}"],
                         capture_output=True, text=True, check=True).stdout
    return (f"Moves the runner image and the vendored skills from sdrf-skills `{old}` to `{new}`.\n\n"
            "- `docker/Dockerfile`: `SDRF_SKILLS_IMAGE` = `ghcr.io/bigbio/sdrf-skills:sha-" + new + "`.\n"
            "- `modules/local/*/skills/`: merged three ways (the skill at the old commit, the pipeline's copy, the skill "
            "at the new commit), so the pipeline's own additions are kept.\n\n"
            "`conf/base.config` keeps the current pin; the image built from this change is pinned by the runner image "
            "workflow's pin pull request once it is published. Check `docs/usage.md`, which names the commits.\n\n"
            f"## sdrf-skills commits\n\n{log}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--skills-repo", required=True)
    ap.add_argument("--to", required=True, help="sdrf-skills commit (the short sha of the image tag)")
    ap.add_argument("--root", default=".")
    ap.add_argument("--body")
    a = ap.parse_args(argv)
    root, repo = Path(a.root), Path(a.skills_repo)
    dockerfile = root / "docker" / "Dockerfile"
    old = dockerfile_sha(dockerfile)
    if a.to.startswith(old) or old.startswith(a.to):
        print(f"up to date: the Dockerfile names sdrf-skills {old}")
        return 0
    conflicts = []
    with tempfile.TemporaryDirectory() as tmp:
        for skill, copy in SKILLS:
            base = _export(repo, old, f"skills/{skill}", Path(tmp) / "base")
            theirs = _export(repo, a.to, f"skills/{skill}", Path(tmp) / "theirs")
            conflicts += [f"{copy}/{c}" for c in merge_tree(base, root / copy, theirs)]
    if conflicts:
        print("conflicts (merge these by hand):\n" + "\n".join(f"  {c}" for c in conflicts))
        return 1
    bump_dockerfile(dockerfile, a.to)
    add_changelog_line(root / "CHANGELOG.md", f"- The runner image and the skills in `modules/local/*/skills/` move to "
                       f"sdrf-skills `{a.to}` (from `{old}`).")
    if a.body:
        Path(a.body).write_text(body(repo, old, a.to))
    print(f"moved from sdrf-skills {old} to {a.to}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
