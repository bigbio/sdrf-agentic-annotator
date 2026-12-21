# Pattern Cards Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Curated pattern cards in bigbio/sdrf-skills, matched deterministically to each dataset and injected into the annotate, refine and revise runs of sdrf-agentic-annotator, with check findings naming their card.

**Architecture:** Cards are Markdown files with YAML front matter under `skills/sdrf-annotate/references/patterns/` in sdrf-skills (Part A). In the pipeline (Part B), `bin/sdrf_patterns.py` loads the cards from the image bundle, builds facts from an SDRF, the PRIDE record, the file list and the sheet's search settings, and renders the matching cards. The evidence sheet embeds them for annotate; `SDRF_COVERAGE` writes them next to `checks.md` for revise; a new plain process `SDRF_PATTERNS` writes them for refine. Check findings get stable ids, and a finding whose id a card names ends with `(pattern card: <id>)`.

**Tech Stack:** Python 3 (standard library + PyYAML, which sdrf-pipelines already installs), Nextflow 26.10 typed processes, pytest, nf-test, GitHub Actions.

**Spec:** `docs/design/2026-12-14-pattern-cards-design.md` (this repository).

## Global Constraints

- Matching calls no model and no network beyond the existing `sdrf-tools fetch`; `sdrf_patterns.py` never fails its task (same contract as `sdrf_sheet.py`).
- Injected block: at most 4 cards and 6,000 characters, whole cards only.
- Card body (everything after the front matter): at most 1,500 characters; sections exactly `## Correct`, `## Common mistake`, `## Why`, `## Where to find the values`, in that order.
- Card rows come from datasets that passed independent review and are merged on sdrf-annotated-datasets main. A card whose rule cannot be confirmed in the specification is dropped.
- Cards target sdrf-skills `main`. Cards directory in the image: `$SDRF_SKILLS_ROOT/skills/sdrf-annotate/references/patterns` (`SDRF_SKILLS_ROOT=/opt/sdrf-skills`, docker/Dockerfile:51).
- Public text (cards, commits, PRs): datasets by accession only; no cluster, path, job or model names; no attribution lines.
- Existing check message text stays byte-identical apart from the appended ` (pattern card: <id>)`.
- Run pipeline tests with `PYTHONPATH=bin python3 -m pytest -q tests/python` (add the sdrf-skills checkout to `PATTERN_CARDS_DIR` for card-linked tests).

## Review Focus

1. **A card file with broken front matter** (bad YAML, missing `id`): the matcher skips that card, lists it under an `errors` key, and still renders the others; the task does not fail.
2. **Inputs missing or empty** (no record, fetch failed, empty SDRF, header-only SDRF, cards directory absent): the matcher writes "No pattern cards apply." or the reason, exit 0.
3. **The cap cuts a matching card**: whole cards only, priority then id order; the output says how many matching cards were left out and names their ids, so the agent can open them.
4. **Trigger text case and NT= forms**: `TMT6plex`, `tmt6plex`, `NT=TMT6plex;AC=UNIMOD:737` and `TMT10plex` all match a `label: [TMT]` trigger through the existing label-class mapping, not string equality.
5. **A check id renamed in the pipeline but still named by a card**: the card-linked test fails (a card's `check:` must be an id the pipeline emits).

---

## Part A: sdrf-skills (branch `feat/pattern-cards` from `origin/main`, in a new worktree)

### Task A1: Card format, index and the three label cards

**Files:**
- Create: `skills/sdrf-annotate/references/patterns/README.md`
- Create: `skills/sdrf-annotate/references/patterns/silac-label-mods.md`, `reagent-sites.md`, `protein-nterm-acetyl.md`
- Create: `tests/test_pattern_cards.py`
- Modify: `skills/sdrf-annotate/SKILL.md` (one line in the modifications/format-rules paragraph: "Worked examples of the most common patterns: [references/patterns/README.md](references/patterns/README.md)")

**Interfaces:**
- Produces: the card schema. Front matter keys: `id` (str, equals file stem), `title` (str), `triggers` (map; keys from `label`, `modification`, `file_words`, `columns`, `record_words`; each a list of str), `check` (str or list of str, optional; ids from Task B1's table), `priority` (int 1–3), `source` (PXD accession). `README.md` has one line per card: `- [<id>](<id>.md) — <title>`.

- [ ] **Step 1: Write the failing test** `tests/test_pattern_cards.py`:

```python
CARDS = Path(__file__).resolve().parents[1] / "skills/sdrf-annotate/references/patterns"
SECTIONS = ["## Correct", "## Common mistake", "## Why", "## Where to find the values"]
TRIGGER_KEYS = {"label", "modification", "file_words", "columns", "record_words"}

def cards():
    return sorted(p for p in CARDS.glob("*.md") if p.name != "README.md")

def split(path):  # -> (front matter dict, body str); front matter between the first two '---' lines
    ...

def test_there_are_cards():
    assert len(cards()) >= 3

@pytest.mark.parametrize("path", cards(), ids=lambda p: p.stem)
def test_card_schema(path):
    meta, body = split(path)
    assert meta["id"] == path.stem
    assert meta["title"] and meta["priority"] in (1, 2, 3)
    assert re.fullmatch(r"PXD\d{6}", meta["source"])
    assert meta["triggers"] and set(meta["triggers"]) <= TRIGGER_KEYS
    assert all(isinstance(v, list) and v for v in meta["triggers"].values())
    for rx in meta["triggers"].get("file_words", []):
        re.compile(rx)
    assert [l for l in body.splitlines() if l.startswith("## ")] == SECTIONS
    assert len(body) <= 1500

@pytest.mark.parametrize("path", cards(), ids=lambda p: p.stem)
def test_correct_block_is_tsv_with_a_header(path):
    _, body = split(path)
    block = body.split("## Correct", 1)[1].split("```", 2)[1]  # first fenced block
    lines = [l for l in block.splitlines()[1:] if l.strip()]
    assert len(lines) >= 2 and all(l.count("\t") == lines[0].count("\t") for l in lines)

def test_readme_lists_every_card():
    readme = (CARDS / "README.md").read_text()
    assert {p.stem for p in cards()} == set(re.findall(r"\]\(([\w-]+)\.md\)", readme))
```

- [ ] **Step 2: Run it to verify it fails**

Run: `python -m pytest tests/test_pattern_cards.py -q`
Expected: FAIL (`test_there_are_cards`: 0 cards; parametrized tests collect nothing).

- [ ] **Step 3: Write README.md and the three cards.** Card rows:
  - `silac-label-mods` (`label: [SILAC]`, `check: label.bare-silac`, priority 1): heavy and light rows of one file with `NT=Label:13C(6)15N(2);AC=UNIMOD:259;TA=K;MT=Variable` and `NT=Label:13C(6)15N(4);AC=UNIMOD:267;TA=R;MT=Variable`. Take the rows from one of PXD011960 (#7255, once merged) or another merged SILAC file that passes `sdrf_label.py` clean.
  - `reagent-sites` (`label: [TMT, iTRAQ, dimethyl]`, `modification: [TMT, iTRAQ, Dimethyl]`, `check: label.reagent-position`, priority 1): correct = `TA=K` and `PP=Any N-term` as two columns; also show `TA=K,N-term` in Why. Mistake = `TA=K;PP=Any N-term` in one cell.
  - `protein-nterm-acetyl` (`modification: [Acetyl]`, `check: [label.terminus-in-ta, label.terminus-both]`, priority 2): correct `NT=Acetyl;AC=UNIMOD:1;PP=Protein N-term;MT=Variable`; mistakes `TA=Protein N-term` and a terminus in both keys.
  Each Why cites the specification section on modification parameters. Mark rows as structure: the Correct block caption reads "Rows from <PXD>; the values belong to that dataset."

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_pattern_cards.py -q`
Expected: PASS.

- [ ] **Step 5: Commit** `git commit -m "Add pattern cards for SILAC labels, reagent sites and protein N-terminal acetyl"`

### Task A2: Design and channel cards

**Files:**
- Create: `skills/sdrf-annotate/references/patterns/fractions.md`, `factor-values.md`, `replicates-batches.md`, `tmt-channel-map.md`, `pulsed-silac-source.md`
- Modify: `skills/sdrf-annotate/references/patterns/README.md`

**Interfaces:**
- Consumes: the schema from Task A1; check ids from Task B1's table.

- [ ] **Step 1: Extend the test**: `test_there_are_cards` asserts `>= 8`.
- [ ] **Step 2: Run it**: `python -m pytest tests/test_pattern_cards.py -q`. Expected: FAIL on the count.
- [ ] **Step 3: Write the five cards.**
  - `fractions` (`file_words: ['(?i)(?:^|[_-])f(?:rac)?\d{1,2}(?:[_.-]|$)', '(?i)fraction']`, `columns: ['comment[fraction identifier]']`, `check: design.cue`): same source name and technical replicate across fractions, fraction identifier 1..n. Mistake: f01–f06 as technical replicates 1–6 with fraction 1 (PXD023858 pattern).
  - `factor-values` (`columns: ['factor value[']` — a prefix match, see B2; `check: [design.hollow, design.uniform, design.id-factor]`): factor equals the compared variable with the same values as its characteristic. Mistakes: all `not available`; a plex/run tag as factor; a sample id as factor.
  - `replicates-batches` (`file_words: ['(?i)rep\d', '(?i)batch', '(?i)_r\d(?:[_.]|$)']`, `check: design.cue`): biological vs technical replicate; MS batch encoded where the spec allows (confirm the column in the spec; drop the batch half if the spec has none).
  - `tmt-channel-map` (`label: [TMT, iTRAQ]`, `check: [channel.one-channel, channel.same-sample]`): one row per file and channel, channel names from the label CV, pooled reference channel's sample described as a pool.
  - `pulsed-silac-source` (`record_words: ['(?i)pulse', '(?i)pSILAC']`, `check: channel.same-sample`): light and heavy rows of one raw file share one source name.
- [ ] **Step 4: Run tests**: Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "Add pattern cards for fractions, factors, replicates and channels"`

### Task A3: Tolerance and label-name cards; open the PR

**Files:**
- Create: `skills/sdrf-annotate/references/patterns/tolerances.md`, `iodotmt-labels.md`; Modify README.md

- [ ] **Step 1: Extend the test**: count `>= 10`. **Step 2:** run, expect FAIL.
- [ ] **Step 3: Write the cards.** `tolerances` (`record_words: ['(?i)ppm', '(?i)tolerance']`, priority 3, no check): precursor in ppm, fragment in Da or ppm per the search; mistake: values swapped. `iodotmt-labels` (`record_words: ['(?i)iodoTMT']`, `modification: [iodoTMT]`, priority 2): label names from the PRIDE label terms.
- [ ] **Step 4: Run the whole suite**: `python -m pytest -q`. Expected: PASS, no new failures.
- [ ] **Step 5: Commit, push, open the PR** (title "Pattern cards: worked examples of the most common SDRF patterns"; body per the public-writing rules: what changes, the card table, evidence = the review findings each card answers, limits, test plan). Do not merge.

---

## Part B: sdrf-agentic-annotator (branch `feat/pattern-cards` from `origin/main`)

### Task B1: Stable check ids

**Files:**
- Modify: `bin/sdrf_label.py`, `bin/sdrf_design.py`, `bin/sdrf_channel.py`
- Test: `tests/python/test_check_ids.py`

**Interfaces:**
- Produces:
  - `sdrf_label.position_findings(sdrf) -> list[tuple[str, str]]` (id, text); `position_problems(sdrf)` becomes `[t for _, t in position_findings(sdrf)]` (unchanged output).
  - `sdrf_label.problems()` keeps its return; its findings carry id `label.label-free-but-labelled`.
  - `check_id(module: str, kind: str) -> str` in each module, or one shared rule: `f"{module}.{kind.replace('_', '-').replace(' ', '-')}"`.
  - Id table (the contract cards use):

| finding | id |
|---|---|
| channel term written as a modification | `label.channel-term` |
| reagent on protein N-terminus only | `label.reagent-protein-nterm` |
| reagent `TA=K;PP=Any N-term` | `label.reagent-position` |
| terminus in both TA= and PP= | `label.terminus-both` |
| position in TA= | `label.terminus-in-ta` |
| SILAC heavy/medium without Label: | `label.bare-silac` |
| label free but a source names a reagent | `label.label-free-but-labelled` |
| design kinds cue, id_factor, hollow, sentinels, uniform | `design.cue`, `design.id-factor`, `design.hollow`, `design.sentinels`, `design.uniform` |
| channel kinds file name, one channel, same sample, and the duplicate-modification kind | `channel.file-name`, `channel.one-channel`, `channel.same-sample`, `channel.<its kind, hyphenated>` |

  - `CHECK_IDS: frozenset[str]` in each module listing its ids.

- [ ] **Step 1: Write the failing test**: one parametrized test per `label.*` id building the minimal SDRF that triggers it (reuse the cases in `tests/python/test_sdrf_label.py`) and asserting `[i for i, _ in sdrf_label.position_findings(f)] == [expected_id]`; one test that `position_problems(f) == [t for _, t in position_findings(f)]` on every case; one test that every design/channel kind maps into the module's `CHECK_IDS`.
- [ ] **Step 2: Run**: `PYTHONPATH=bin python3 -m pytest -q tests/python/test_check_ids.py`. Expected: FAIL (`AttributeError: position_findings`).
- [ ] **Step 3: Implement** in `bin/sdrf_label.py` by moving the body of `position_problems` into `position_findings`, appending `(id, text)` with the table's ids; add `CHECK_IDS` to the three modules.
- [ ] **Step 4: Run the whole suite**: `PYTHONPATH=bin python3 -m pytest -q tests/python`. Expected: all pass (203 + new).
- [ ] **Step 5: Commit** `git commit -m "Give each check finding a stable id"`

### Task B2: The matcher `bin/sdrf_patterns.py`

**Files:**
- Create: `bin/sdrf_patterns.py`
- Test: `tests/python/test_sdrf_patterns.py` (fixture cards written in `tmp_path`, not the real catalog)

**Interfaces:**
- Consumes: `sdrf_sheet.label_class`, `sdrf_label.label_classes`, `sdrf_label.record_classes` for label facts.
- Produces:
  - `load_cards(cards_dir: str | Path) -> tuple[list[dict], list[str]]`: cards (front matter + `body` + `path`) and error strings for skipped files.
  - `facts(sdrf=None, record=None, files=None, settings=None) -> dict[str, set[str]]` with keys `label` (classes: tmt, itraq, silac, dimethyl, label free), `modification` (lower-case NT= names from the SDRF and from settings items with field `modification`), `columns` (lower-case SDRF headers), `file_names` (run file names from the SDRF `comment[data file]` and from `files` JSON), `record_text` (lower-case title, description, sample/data protocols and quantification methods of the record, joined).
  - `matches(card: dict, facts: dict) -> bool`: OR across trigger keys. `label`: card values lower-cased and mapped through `label_classes` intersect `facts['label']`. `modification`: a card value is a case-insensitive prefix of a fact name (`tmt` matches `tmt6plex`). `columns`: case-insensitive prefix of a header. `file_words`: `re.search` on any file name. `record_words`: `re.search` on `record_text`.
  - `select(cards, facts, max_cards=4, max_chars=6000) -> tuple[list[dict], list[dict]]`: (chosen, left_out), ordered by priority then id, whole cards only.
  - `render(chosen, left_out, errors) -> str`: heading `## Patterns that apply to this dataset`; the line "Each card shows structure. Its rows and values belong to the source dataset it names: never copy them into this dataset."; each card as `### <title> (<id>, from <source>)` + body; then, if any, "Also matching, left out for space: <ids> (open them at $SDRF_SKILLS_ROOT/skills/sdrf-annotate/references/patterns/<id>.md)". No match: `## Patterns that apply to this dataset\n\nNo pattern cards apply.\n`.
  - `check_map(cards) -> dict[str, str]`: check id → card id (first by priority on a tie).
  - CLI: `sdrf_patterns.py --cards DIR [--sdrf F] [--record pride.json] [--files files.json] [--settings sheet.json] --out patterns.md [--max-cards 4] [--max-chars 6000]`; always exit 0; on any exception writes the heading and `- the pattern cards could not be matched: <ExcType: msg>`.

- [ ] **Step 1: Write the failing tests** (names and assertions):
  - `test_label_trigger_matches_tmt_variants`: SDRF label `TMT126` and modification `NT=TMT6plex;AC=UNIMOD:737;TA=K` → a `label: [TMT]` card matches; a `label: [SILAC]` card does not.
  - `test_modification_prefix_is_case_insensitive`: `modification: [Dimethyl]` matches `NT=dimethyl:2H(4)`.
  - `test_file_words_match_file_list_json`: `files` JSON with `x_f01.raw` matches `file_words: ['(?i)_f\d{2}']` with no SDRF given.
  - `test_record_words_match_record`: record description "pulsed SILAC" matches `record_words: ['(?i)pulse']`.
  - `test_columns_prefix`: header `factor value[treatment]` matches `columns: ['factor value[']`.
  - `test_cap_keeps_whole_cards_in_priority_order`: 6 matching cards, `max_cards=4` → chosen ids are the 4 lowest (priority, id); left_out has 2; rendered text names both left-out ids.
  - `test_char_cap`: two cards of 4,000 characters, `max_chars=6000` → one chosen.
  - `test_broken_card_is_skipped_and_reported`: one file with invalid YAML → `load_cards` returns the others and one error naming the file.
  - `test_no_inputs_writes_no_match` and `test_missing_cards_dir_exits_zero` (CLI via `main([...])` returns 0, output file has the heading).
  - `test_check_map`: cards with `check: label.bare-silac` and `check: [design.hollow, design.uniform]` → the three ids map to their card ids.
- [ ] **Step 2: Run**: `PYTHONPATH=bin python3 -m pytest -q tests/python/test_sdrf_patterns.py`. Expected: FAIL (`ModuleNotFoundError: sdrf_patterns`).
- [ ] **Step 3: Implement** `bin/sdrf_patterns.py` (executable, `#!/usr/bin/env python3`, docstring in the style of `sdrf_sheet.py`); front matter via `yaml.safe_load` on the text between the first two `---` lines.
- [ ] **Step 4: Run the whole suite**. Expected: all pass.
- [ ] **Step 5: Commit** `git commit -m "Match pattern cards to a dataset without a model"`

### Task B3: Card ids in check findings, and checks reach revise

**Files:**
- Modify: `bin/sdrf_label.py`, `bin/sdrf_design.py`, `bin/sdrf_channel.py` (`section(..., cards=None)` where `cards` is a `check_map`), `bin/sdrf_checks.py` (`report(..., cards_dir=None)`, CLI `--cards DIR`)
- Modify: `modules/local/sdrf_coverage/main.nf` (pass `--cards "$SDRF_SKILLS_ROOT/skills/sdrf-annotate/references/patterns"`; also run `sdrf_patterns.py --sdrf ${sdrf} [--record/--files when fetched] --out ${pxd}.patterns.md`; output gains `patterns: file("${pxd}.patterns.md")`)
- Modify: `modules/local/sdrf_review/main.nf` (output passes through `checks` and `patterns`), `subworkflows/local/score_sdrf/main.nf`, `subworkflows/local/review_revise/main.nf`, `subworkflows/local/revise_sdrf/main.nf` (carry `checks` and `patterns` of the reviewed SDRF into the revise record)
- Modify: `modules/local/sdrf_revise/main.nf`: input `checks: Path?`, `patterns: Path?`; prompt lines: "Read ${checks}: each finding marked `(pattern card: <id>)` has a worked example at `$SDRF_SKILLS_ROOT/skills/sdrf-annotate/references/patterns/<id>.md`; open it before fixing that finding." and "Read ${patterns} before you start." (each line only when the file is present)
- Test: `tests/python/test_check_ids.py` (extend), nf-test `tests/modules/` for SDRF_COVERAGE output names if a module test exists there

**Interfaces:**
- Consumes: `sdrf_patterns.load_cards`, `check_map` (Task B2); ids (Task B1).
- Produces: a finding line `- <kind>: <text> (pattern card: <card id>)` (label position lines: `- <text> (pattern card: <card id>)`); revise records with optional `checks`, `patterns`.

- [ ] **Step 1: Write the failing tests**: `test_section_appends_card_id` (label section with `cards={"label.reagent-position": "reagent-sites"}` on the dimethyl case ends that line with ` (pattern card: reagent-sites)`); `test_section_unchanged_without_cards` (byte-identical to the pre-change output on every existing label/design/channel test case); `test_report_reads_cards_dir` (fixture cards dir → the report contains the card id).
- [ ] **Step 2: Run**: expect FAIL (`TypeError: unexpected keyword 'cards'`).
- [ ] **Step 3: Implement** the Python, then the Nextflow wiring. Join `checks`/`patterns` by `pxd` exactly as `review` is joined in `review_revise` (round 1 from `SCORE_SDRF.out.review`, round 2 from `REVISE_ROUND_1.out.review`).
- [ ] **Step 4: Verify**: `PYTHONPATH=bin python3 -m pytest -q tests/python` → all pass; `nextflow lint -format . && git diff --exit-code` → clean; `nf-test test tests/` → pass (stub runs).
- [ ] **Step 5: Commit** `git commit -m "Name the pattern card in check findings and pass the checks to revise"`

### Task B4: Cards in the evidence sheet (annotate)

**Files:**
- Modify: `bin/sdrf_sheet.py` (`build_sheet(..., cards_dir=None)`; CLI `--cards DIR`; `sheet["patterns"]` = rendered text from `sdrf_patterns` with `record=evidence/pride.json`, `files=evidence/files.json`, `settings=sheet["settings"]`, no SDRF)
- Modify: `modules/local/sdrf_prefill/main.nf` (pass `--cards "$SDRF_SKILLS_ROOT/skills/sdrf-annotate/references/patterns"`)
- Test: `tests/python/test_sdrf_sheet.py` (extend)

**Interfaces:**
- Consumes: `sdrf_patterns.facts`, `select`, `render` (Task B2).
- Produces: `render(sheet, limit=12000)` returns the existing sheet (still capped at `limit`) followed by `sheet["patterns"]` uncapped by `limit` (the pattern block has its own 6,000 cap); the block sits after "Similar SDRFs"; `sdrf_qc.py`'s raw-file section is still appended after it by the module.

- [ ] **Step 1: Write the failing tests**: `test_sheet_includes_matching_cards` (record with TMT quantification + fixture cards → rendered sheet contains `## Patterns that apply to this dataset` and the TMT card title, after `## 5. Similar SDRFs`); `test_patterns_do_not_shrink_the_methods_excerpt` (same inputs with and without cards → the methods excerpt text is identical); `test_sheet_without_cards_dir_is_unchanged` (byte-identical to current output).
- [ ] **Step 2: Run**: expect FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Verify**: pytest suite passes; `nextflow lint` clean.
- [ ] **Step 5: Commit** `git commit -m "Add the matching pattern cards to the evidence sheet"`

### Task B5: Cards for refine (`SDRF_PATTERNS`)

**Files:**
- Create: `modules/local/sdrf_patterns/main.nf`: plain process, label `process_single`, input `record(pxd: String, sdrf: Path)`, output `record(pxd: pxd, patterns: file("${pxd}.patterns.md"))`; script: `sdrf-tools fetch ${pxd} --no-paper --out evidence` (on failure continue without record/files), then `sdrf_patterns.py --cards "$SDRF_SKILLS_ROOT/skills/sdrf-annotate/references/patterns" --sdrf ${sdrf} [--record evidence/pride.json --files evidence/files.json] --out ${pxd}.patterns.md`; never fails (errorStrategy as SDRF_COVERAGE for exit 2, at most 3 retries, then run without the record).
- Modify: `workflows/sdrf_agentic_annotator.nf` (refine branch: `SDRF_PATTERNS(ch_frozen.map { r -> record(pxd: r.pxd, sdrf: r.agent_baseline) })`, joined by `pxd` into the SDRF_REFINE record; gated by `params.pattern_cards`)
- Modify: `modules/local/sdrf_refine/main.nf` (input `patterns: Path?`; prompt line when present: "Read ${patterns} before Step 0.5: it holds worked examples of the patterns that apply to this dataset.")
- Modify: `nextflow.config`, `nextflow_schema.json` (`pattern_cards`, boolean, default `true`, "Inject the matching sdrf-skills pattern cards into annotate, refine and revise"); when false, B3/B4/B5 pass no cards (`--cards` omitted, SDRF_PATTERNS not run)
- Modify: `docs/usage.md` (one paragraph), `docs/output.md` (`<pxd>.patterns.md`), `CHANGELOG.md`
- Test: `tests/modules/local/sdrf_patterns/main.nf.test` (stub run produces `<pxd>.patterns.md`), `tests/refine.nf.test` still passes

- [ ] **Step 1: Write the failing nf-test** for the module stub output name. **Step 2:** run `nf-test test tests/modules/local/sdrf_patterns`, expect FAIL (module missing).
- [ ] **Step 3: Implement** the module, wiring, parameter and docs.
- [ ] **Step 4: Verify**: `nf-test test tests/` passes; `nextflow lint -format . && git diff --exit-code` clean; `nextflow config -profile test,docker . > /dev/null` with `--pattern_cards false` and `true`.
- [ ] **Step 5: Commit** `git commit -m "Give the refine agent the pattern cards that apply"`

### Task B6: Card-linked tests, CI job, pins and skill copies

**Files:**
- Create: `tests/python/test_pattern_cards_link.py`
- Modify: `.github/workflows/ci.yml` (new job `pytest`: checkout; `actions/checkout` of `bigbio/sdrf-skills` at the commit in `docker/Dockerfile`'s `SDRF_SKILLS_IMAGE` tag into `sdrf-skills/`; `pip install pyyaml pytest`; `PATTERN_CARDS_DIR=sdrf-skills/skills/sdrf-annotate/references/patterns PYTHONPATH=bin python -m pytest -q tests/python`)
- Modify: `docker/Dockerfile` (`SDRF_SKILLS_IMAGE` to the sdrf-skills commit that merged Part A), `conf/base.config` (runner image digest, after the runner image workflow builds it), `modules/local/{sdrf_annotate,sdrf_refine,sdrf_revise}/skills/sdrf-annotate/` (re-synced copy of the skill from that commit, `references/patterns/` included)

**Interfaces:**
- Consumes: card schema (A1), ids (B1), `load_cards`/`check_map` (B2).

- [ ] **Step 1: Write the tests** (skipped with a clear reason when `PATTERN_CARDS_DIR` is unset):
  - `test_every_card_check_is_an_emitted_id`: every `check:` id is in `sdrf_label.CHECK_IDS | sdrf_design.CHECK_IDS | sdrf_channel.CHECK_IDS`.
  - `test_correct_rows_pass_and_mistake_rows_fail_the_linked_check`: for each card with a `check:` in `label.*`, write the Correct and Common mistake TSV blocks to files; the linked id is absent from `position_findings` on Correct and present on Common mistake. For `design.*` and `channel.*`, the same with `problems()` kinds mapped through B1's rule (cards whose blocks are too small for a design check, below `MIN_RUNS`, are listed in an explicit `SMALL_BLOCKS` set in the test with a one-line reason each).
- [ ] **Step 2: Run** with `PATTERN_CARDS_DIR` pointing at the Part A branch checkout. Expected: PASS if Part A's cards are right; a FAIL here means a card or a check is wrong: fix the card in Part A, not the test.
- [ ] **Step 3: After Part A merges**: bump `SDRF_SKILLS_IMAGE`, re-sync the three skill copies (`rsync -a --delete <sdrf-skills>/skills/sdrf-annotate/ modules/local/<m>/skills/sdrf-annotate/` for each module), push, let the runner image build, then set the new digest in `conf/base.config`.
- [ ] **Step 4: Verify**: CI green on the PR, including the new pytest job; `git diff --stat` on the skill copies shows only upstream changes.
- [ ] **Step 5: Commit, push, open the PR**. Do not merge without the user's approval.

### Task B7: A/B measurement (after both PRs merge)

- [ ] Run refine on the 16 refix4 datasets plus the rejected pilot datasets twice: `--pattern_cards false` and `true`, same models and settings.
- [ ] Compare: refined PASS count, check findings per carded id, and independent-review rejections for the carded patterns (one reviewer batch per arm). Success per the spec: fewer rejections and findings for carded patterns, no drop in PASS rate, run time within +5 %.
- [ ] Report the table to the user; contribute approved files one PR per dataset as usual.
