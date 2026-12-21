#!/usr/bin/env python3
"""Pick the sdrf-skills pattern cards that apply to a dataset and write them for the agent, without calling a model.

usage: sdrf_patterns.py --cards DIR --out patterns.md [--sdrf F] [--record pride.json] [--files files.json]
                        [--settings sheet.json] [--max-cards 4] [--max-chars 6000]

A pattern card (skills/sdrf-annotate/references/patterns/<id>.md in sdrf-skills) is a worked example of one
common SDRF pattern: YAML front matter (id, title, triggers, check, priority, source) and a short body. A card
applies when any of its triggers matches a fact of the dataset:
  label         the label classes (tmt, itraq, silac, dimethyl) of the SDRF's labels and modifications and of
                the record's quantification methods
  modification  a prefix of a modification name: NT= in the SDRF, the record's identified PTMs, or the
                sheet's search settings and modification term matches
  columns       a prefix of an SDRF column name
  file_words    a regular expression found in a run file name (SDRF data files or files.json)
  record_words  a regular expression found in the record's title, description, protocols or methods
Matching cards are written in priority then id order, whole cards only, at most --max-cards cards and
--max-chars characters; the ids of the cards left out are listed. Every input is optional. The script never
fails: what went wrong is written in the output instead.
"""
import csv
import json
import re
import sys
from pathlib import Path

import yaml

import sdrf_label
import sdrf_sheet

HEADING = "## Patterns that apply to this dataset"
NO_CARDS_DIR = f"{HEADING}\n\nNo pattern cards apply (no cards directory in this image).\n"
STRUCTURE_NOTE = ("Each card shows structure. Its rows and values belong to the source dataset it names: "
                  "never copy them into this dataset.")
CARDS_PATH = "$SDRF_SKILLS_ROOT/skills/sdrf-annotate/references/patterns"
RECORD_FIELDS = ("title", "projectDescription", "sampleProcessingProtocol", "dataProcessingProtocol")
MAX_CARDS = 4
MAX_CHARS = 6000


def load_cards(cards_dir):
    """(cards, errors): each card is its front matter plus `body` and `path`; a file that cannot be read is an error."""
    cards, errors = [], []
    for path in sorted(Path(cards_dir).glob("*.md")):
        if path.name == "README.md":
            continue
        try:
            _, front, body = path.read_text(encoding="utf-8").split("---\n", 2)
            meta = yaml.safe_load(front)
            if not isinstance(meta, dict) or not meta.get("id") or not isinstance(meta.get("triggers"), dict):
                raise ValueError("front matter needs an id and triggers")
        except Exception as e:  # noqa: BLE001 - one bad card must not hide the others
            errors.append(f"{path.name}: {type(e).__name__}: {e}"[:300])
            continue
        cards.append(dict(meta, body=body.strip() + "\n", path=str(path)))
    return cards, errors


def _read_json(value):
    if value is None or isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(Path(value).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - an unreadable input states nothing
        return None


def _label_classes(values):
    out = set()
    for v in values:
        nt = re.search(r"(?:^|;)\s*NT=([^;]+)", v)
        cls = sdrf_sheet.label_class((nt.group(1) if nt else v).strip())
        if cls in ("tmt", "itraq", "silac", "dimethyl"):
            out.add(cls)
    return out


def facts(sdrf=None, record=None, files=None, settings=None):
    """The facts cards are matched against: label, modification, columns, file_names (sets) and record_text."""
    out = {"label": set(), "modification": set(), "columns": set(), "file_names": set(), "record_text": ""}
    if sdrf:
        try:
            with open(sdrf, newline="", encoding="utf-8-sig", errors="replace") as fh:
                rows = list(csv.reader(fh, delimiter="\t"))
        except OSError:
            rows = []
        if rows:
            head = [h.strip().lower() for h in rows[0]]
            out["columns"] = set(head)
            col = lambda name: [r[i].strip() for r in rows[1:] for i, h in enumerate(head) if h == name and i < len(r)]  # noqa: E731
            mods = [m for m in col("comment[modification parameters]") if m.lower() not in sdrf_label.SENTINELS]
            out["label"] |= _label_classes(col("comment[label]"))
            out["label"] |= sdrf_label.label_classes(" ".join(mods)) | ({"dimethyl"} if sdrf_label.DIMETHYL.search(" ".join(mods)) else set())
            for m in mods:
                name = re.search(r"(?:^|;)\s*NT=([^;]+)", m)
                out["modification"].add((name.group(1) if name else m).strip().lower())
            out["file_names"] |= {f for f in col("comment[data file]") if f}
    rec = _read_json(record)
    if isinstance(rec, dict):
        out["label"] |= sdrf_label.record_classes(rec)
        methods = [str(q.get("name", "")) for q in rec.get("quantificationMethods") or [] if isinstance(q, dict)]
        out["record_text"] = " ".join([str(rec.get(k) or "") for k in RECORD_FIELDS] + methods)
        ptms = rec.get("identifiedPTMStrings") or []
        out["modification"] |= {str(p.get("name", "") if isinstance(p, dict) else p).strip().lower() for p in ptms} - {""}
    listing = _read_json(files)
    if isinstance(listing, dict):
        out["file_names"] |= {str(f.get("fileName") if isinstance(f, dict) else f) for f in listing.get("files") or []}
    items = _read_json(settings)
    if isinstance(items, dict):
        items = items.get("settings")
    for item in items or []:
        if isinstance(item, dict) and item.get("field") == "modification" and item.get("value"):
            out["modification"].add(str(item["value"]).strip().lower())
    return out


def _list(value):
    return [value] if isinstance(value, str) else list(value or [])


def matches(card, facts):
    """True when any trigger of the card matches a fact (OR across trigger kinds and values)."""
    t = card.get("triggers") or {}
    if _label_classes(_list(t.get("label"))) & set(facts.get("label") or ()):
        return True
    mods = facts.get("modification") or ()
    if any(m.startswith(v.lower()) for v in _list(t.get("modification")) for m in mods):
        return True
    cols = facts.get("columns") or ()
    if any(c.startswith(v.lower()) for v in _list(t.get("columns")) for c in cols):
        return True
    names = facts.get("file_names") or ()
    if any(re.search(rx, n) for rx in _list(t.get("file_words")) for n in names):
        return True
    text = facts.get("record_text") or ""
    return any(re.search(rx, text) for rx in _list(t.get("record_words")))


def _block(card):
    return f"### {card.get('title', card['id'])} ({card['id']}, from {card.get('source', 'unknown')})\n\n{card['body']}"


def select(cards, facts, max_cards=MAX_CARDS, max_chars=MAX_CHARS, errors=()):
    """(chosen, left_out): the matching cards in priority then id order, whole cards within both caps.

    max_chars bounds the whole rendered block (render(chosen, left_out, errors)), not only the cards.
    """
    found = sorted((c for c in cards if matches(c, facts)), key=lambda c: (c.get("priority", 3), c["id"]))
    chosen = []
    for c in found:
        if len(chosen) < max_cards and len(render(chosen + [c], [], errors)) <= max_chars:
            chosen.append(c)

    def rest():
        return [c for c in found if c not in chosen]

    # the "left out" line is known only now: drop the lowest-priority chosen cards until the whole block fits
    while chosen and len(render(chosen, rest(), errors)) > max_chars:
        chosen.pop()
    return chosen, rest()


def render(chosen, left_out, errors):
    if not chosen and not left_out and not errors:
        return f"{HEADING}\n\nNo pattern cards apply.\n"
    out = [HEADING, ""]
    if chosen:
        out += [STRUCTURE_NOTE, ""] + [_block(c) for c in chosen]
    else:
        out += ["No pattern cards apply.", ""]
    if left_out:
        ids = ", ".join(c["id"] for c in left_out)
        out += [f"Also matching, left out for space: {ids} (open them at {CARDS_PATH}/<id>.md).", ""]
    if errors:
        out += ["Cards that could not be read: " + "; ".join(errors), ""]
    return "\n".join(out)


def check_map(cards):
    """{check id: card id}: the card each check finding should name (the higher-priority card on a tie)."""
    out = {}
    for c in sorted(cards, key=lambda c: (c.get("priority", 3), c["id"])):
        for cid in _list(c.get("check")):
            out.setdefault(cid, c["id"])
    return out


def main(argv):
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--cards", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--sdrf")
    ap.add_argument("--record")
    ap.add_argument("--files")
    ap.add_argument("--settings")
    ap.add_argument("--max-cards", type=int, default=MAX_CARDS)
    ap.add_argument("--max-chars", type=int, default=MAX_CHARS)
    a = ap.parse_args(argv)
    try:
        if not Path(a.cards).is_dir():
            text = NO_CARDS_DIR
        else:
            cards, errors = load_cards(a.cards)
            chosen, left = select(cards, facts(a.sdrf, a.record, a.files, a.settings), a.max_cards, a.max_chars, errors)
            text = render(chosen, left, errors)
    except Exception as e:  # noqa: BLE001 - never fail the task: write what went wrong instead
        text = f"{HEADING}\n\n- the pattern cards could not be matched: {type(e).__name__}: {e}"[:600] + "\n"
    Path(a.out).write_text(text, encoding="utf-8")
    print(f"wrote {a.out}: {len(text)} characters")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
