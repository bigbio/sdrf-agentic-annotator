""".github/scripts/pin_runner_image.py: pin a newly built runner image by digest in conf/base.config.

Run with:
    python -m pytest tests/python/test_pin_runner_image.py
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / ".github" / "scripts"))
import pin_runner_image as pin  # noqa: E402

OLD = "sha256:" + "a" * 64
NEW = "sha256:" + "b" * 64
CONFIG = f"""process {{
    withLabel: process_single {{
        container = 'ghcr.io/bigbio/sdrf-agentic-annotator:dev@{OLD}'
    }}
}}
agent {{
    container = 'ghcr.io/bigbio/sdrf-agentic-annotator:dev@{OLD}'
    other = 'ghcr.io/other/image:dev@{OLD}'
}}
"""


def test_both_pins_move_to_the_new_digest_and_nothing_else_changes(tmp_path):
    f = tmp_path / "base.config"
    f.write_text(CONFIG)
    assert pin.pin(f, NEW) == 2
    assert f.read_text() == CONFIG.replace(f"sdrf-agentic-annotator:dev@{OLD}", f"sdrf-agentic-annotator:dev@{NEW}")


def test_pinning_the_digest_already_pinned_changes_nothing(tmp_path):
    f = tmp_path / "base.config"
    f.write_text(CONFIG.replace(OLD, NEW))
    assert pin.pin(f, NEW) == 0
    assert f.read_text() == CONFIG.replace(OLD, NEW)


def test_a_config_without_a_pin_is_an_error(tmp_path):
    f = tmp_path / "base.config"
    f.write_text("process { cpus = 1 }\n")
    with pytest.raises(SystemExit):
        pin.pin(f, NEW)


def test_a_malformed_digest_is_an_error(tmp_path):
    f = tmp_path / "base.config"
    f.write_text(CONFIG)
    with pytest.raises(SystemExit):
        pin.pin(f, "sha256:123")
