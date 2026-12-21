"""The sdrf-skills pattern cards agree with the checks that name them.

Reads the cards from PATTERN_CARDS_DIR (the sdrf-skills `skills/sdrf-annotate/references/patterns` folder at the
commit the runner image pins); skipped when it is not set. A failure here means a card or a check is wrong: fix
the card in sdrf-skills, not this test.
"""
import os
import re
from pathlib import Path

import pytest

import sdrf_channel
import sdrf_design
import sdrf_label
import sdrf_patterns

CARDS_DIR = os.environ.get("PATTERN_CARDS_DIR")
if CARDS_DIR and not Path(CARDS_DIR).is_dir():
    CARDS_DIR = None  # the pinned sdrf-skills commit predates the cards
pytestmark = pytest.mark.skipif(not CARDS_DIR, reason="PATTERN_CARDS_DIR is not set or has no cards (sdrf-skills checkout)")
EMITTED = sdrf_label.CHECK_IDS | sdrf_design.CHECK_IDS | sdrf_channel.CHECK_IDS


def cards():
    if not CARDS_DIR:
        return []
    found, errors = sdrf_patterns.load_cards(CARDS_DIR)
    assert errors == []
    return found


def linked(card):
    return [card["check"]] if isinstance(card.get("check"), str) else list(card.get("check") or [])


def block(card, section, tmp_path):
    part = card["body"].split(section, 1)[1].split("\n## ", 1)[0]
    text = re.findall(r"```[^\n]*\n(.*?)```", part, re.S)[0]
    path = tmp_path / f"{card['id']}-{section.strip('# ').replace(' ', '-')}.sdrf.tsv"
    path.write_text(text)
    return path


def found_ids(sdrf):
    ids = {i for i, _ in sdrf_label.position_findings(sdrf)}
    ids |= {sdrf_design.check_id(k) for k, _ in sdrf_design.problems(sdrf)}
    ids |= {sdrf_channel.check_id(k) for k, _ in sdrf_channel.problems(sdrf)}
    return ids


def test_there_are_cards():
    assert len(cards()) >= 10


@pytest.mark.parametrize("card", cards(), ids=lambda c: c["id"])
def test_every_card_check_is_an_emitted_id(card):
    assert set(linked(card)) <= EMITTED, set(linked(card)) - EMITTED


@pytest.mark.parametrize("card", [c for c in cards() if linked(c)], ids=lambda c: c["id"])
def test_correct_rows_pass_and_mistake_rows_fail_the_linked_check(card, tmp_path):
    ids = set(linked(card))
    assert not ids & found_ids(block(card, "## Correct", tmp_path)), "a linked check flags the correct rows"
    assert ids & found_ids(block(card, "## Common mistake", tmp_path)), "no linked check flags the mistake rows"


def test_card_ids_appear_in_the_checks(tmp_path):
    """End to end: the reagent-sites mistake rows, checked with the real cards, name their card."""
    card = next(c for c in cards() if c["id"] == "reagent-sites")
    text = sdrf_label.section(block(card, "## Common mistake", tmp_path), cards=sdrf_patterns.check_map(cards()))
    assert "(pattern card: reagent-sites)" in text


def test_each_check_id_is_linked_by_one_card():
    seen = {}
    for c in cards():
        for cid in linked(c):
            assert cid not in seen, f"{cid} is linked by {seen[cid]} and {c['id']}"
            seen[cid] = c["id"]
