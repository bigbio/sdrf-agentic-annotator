"""The review must fail a multiplexed SDRF whose channel-to-sample map is inferred rather than stated."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_review_prompt_fails_inferred_channel_maps():
    text = (ROOT / "modules" / "local" / "sdrf_review" / "main.nf").read_text()
    assert "channel map source section" in text
    assert "reporter intensities" in text
    assert "needs manual curation" in text
