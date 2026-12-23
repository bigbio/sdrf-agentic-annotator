#!/usr/bin/env python3
"""Pin a runner image by digest in conf/base.config.

usage: pin_runner_image.py DIGEST [--config conf/base.config] [--changelog CHANGELOG.md --commit SHA --skills SHA]

Replaces every `ghcr.io/bigbio/sdrf-agentic-annotator:dev@sha256:<digest>` in the config (the plain processes and
the agent container) with DIGEST. Prints the number of pins changed: 0 when DIGEST is already pinned. With
--changelog, adds a line under the unreleased `### \\`Changed\\`` heading naming the commit the image was built
from and its sdrf-skills bundle.
"""
import argparse
import re
import sys
from pathlib import Path

PIN = re.compile(r"(ghcr\.io/bigbio/sdrf-agentic-annotator:dev@)(sha256:[0-9a-f]{64})")
DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")


def pin(config, digest):
    """Point every pin in `config` at `digest`; returns how many changed."""
    if not DIGEST.match(digest):
        sys.exit(f"not an image digest: {digest!r}")
    p = Path(config)
    text = p.read_text()
    found = PIN.findall(text)
    if not found:
        sys.exit(f"{config}: no pinned runner image (ghcr.io/bigbio/sdrf-agentic-annotator:dev@sha256:...)")
    changed = sum(1 for _, d in found if d != digest)
    if changed:
        p.write_text(PIN.sub(lambda m: m.group(1) + digest, text))
    return changed


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("digest")
    ap.add_argument("--config", default="conf/base.config")
    ap.add_argument("--changelog")
    ap.add_argument("--commit", default="")
    ap.add_argument("--skills", default="")
    a = ap.parse_args(argv)
    n = pin(a.config, a.digest)
    print(n)
    if n and a.changelog:
        sys.path.insert(0, str(Path(__file__).parent))
        from sync_sdrf_skills import add_changelog_line
        add_changelog_line(a.changelog, f"- `conf/base.config` pins the runner image built from main at `{a.commit[:7]}` "
                           f"with the sdrf-skills `sha-{a.skills}` bundle (`{a.digest[:15]}`).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
