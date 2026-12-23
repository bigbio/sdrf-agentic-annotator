# Pattern cards: worked examples injected into annotation runs

Date: 2026-12-14. Status: draft for approval.

## Intent

The annotating agents keep making the same handful of mistakes: SILAC heavy channels without a
`Label:` modification, a labelling reagent written as `TA=K;PP=Any N-term`, factors that are
`not available` on every row, fractions or MS batches not encoded, swapped tolerances, acetyl at a
protein N-terminus written as a site. The rules exist in prose in the `sdrf-annotate` skill, and checks
(`sdrf_label.py`, `sdrf_design.py`) catch some of them afterwards, but the agents still make them, and the
two "similar SDRFs" in the evidence sheet are chosen by resemblance, not correctness (30 files on main
carry the reagent-site error).

A **pattern card** is a short, correct, worked example of one common situation. The aim, in order:

1. **Steer the agents** (main goal): the cards that apply to a dataset are put in front of the agent in
   every run, without relying on the agent choosing to read them.
2. **Reference for curators**: the same cards are readable on GitHub and a PR review can link to one.

The idea came from a curator (Timo): the catalog lives in sdrf-skills and is used by the annotator.

## Goals

- A catalog of about 10 cards in bigbio/sdrf-skills, one Markdown file per pattern.
- The pipeline matches cards to a dataset deterministically (no model) and injects the matching ones
  into the annotate, refine and revise steps.
- Each check finding that has a card names it, so the agent that fixes the finding sees the example.
- Every card's rows are tested: the correct rows pass the linked check, the wrong rows fail it.

## Non-goals

- No model-based matching or retrieval.
- Not a replacement for the similar SDRFs or the prose rules; cards add to them.
- No rewriting of existing files on sdrf-annotated-datasets from the cards (out of scope; the user
  decides that separately).
- No cards for rare designs. A card earns its place by a pattern seen repeatedly in reviews or checks.

## Anti-goals (a failure even if it works)

- A card that contradicts the specification or the validator.
- Agents copying a card's sample values (organism, tissue, sample names) into another dataset. Cards show
  structure; their values are labelled as belonging to the source dataset.
- Prompt bloat that pushes the paper evidence out: the injected block has a hard size cap.
- Cards that drift from the checks: a card whose linked check no longer flags its wrong rows fails CI.

## Approaches considered

| Approach | Trade-off | Decision |
|---|---|---|
| A. Cards in sdrf-skills; the skill tells the agent to open matching cards | Simple, works for manual users; relies on the agent choosing to read them, which is how the prose rules get skipped today | Comes for free with B (the skill index points to the cards) |
| **B. Same cards; the pipeline matches and injects them, checks name them** | Delivery is guaranteed for the patterns we keep seeing; costs a small matcher and a trigger block per card | **Chosen** |
| C. Cards only in the pipeline | Fast to start; invisible to sdrf-skills users and curators | Dropped |

## Design

### 1. Card format (bigbio/sdrf-skills)

Target: sdrf-skills `main` (the layout the pinned runner image and the pipeline's skill copies use;
the 0.2.0 plugin release predates `references/`). Location: `skills/sdrf-annotate/references/patterns/<id>.md`, plus `patterns/README.md` listing every
card with one line each (this is the index curators and manual users read, and what the skill links to).

Each card is Markdown with YAML front matter:

```yaml
---
id: silac-label-mods            # kebab-case, equals the file name
title: SILAC heavy and medium channels carry a Label modification
triggers:                       # any one group matching selects the card (OR across keys)
  label: [SILAC]                # label class of comment[label] values or the record's quantification
  modification: []              # NT= names in the SDRF or deposited search settings, case-insensitive
  file_words: []                # regexes on run file names (e.g. '(?i)_f\d{1,2}\b', '(?i)frac')
  columns: []                   # SDRF column names present (e.g. 'comment[fraction identifier]')
check: label.bare-silac         # optional: the id of the check finding this card explains
priority: 1                     # 1 = most often wrong; used when the cap forces a choice
source: PXD0xxxxx               # dataset the rows come from, approved and merged
---
```

Body, in this order and nothing else:

- `## Correct` — a TSV block with the header and 2–6 rows showing only the columns that matter.
- `## Common mistake` — the same rows written the way agents and old files get it wrong.
- `## Why` — at most three sentences, citing the spec section.
- `## Where to find the values` — one or two lines: which deposited file or paper section holds them.

Rows come from datasets that passed independent review and are merged on main. Body size: at most
1,500 characters per card.

### 2. Initial cards (from reviewer rejections and check findings, Dec 2026)

The pattern column describes the **correct** form each card teaches.

| id | correct pattern (what the card's `## Correct` block shows) | check id |
|---|---|---|
| silac-label-mods | heavy/medium channels with `Label:13C(6)...` mods | `label.bare-silac` |
| reagent-sites | TMT/iTRAQ/dimethyl at K and peptide N-term as separate entries, or `TA=K,N-term`; the mistake is `TA=K;PP=Any N-term` | `label.reagent-position` |
| protein-nterm-acetyl | `NT=Acetyl;PP=Protein N-term`, no residue TA | `label.terminus-in-ta` |
| pulsed-silac-source | light and heavy rows of one raw file share one source name | — |
| tmt-channel-map | one row per file and channel, channel names, pooled reference channel | `channel.*` where one fits |
| fractions | `comment[fraction identifier]`, same source name across fractions; fractions are not technical replicates | `design.*` where one fits |
| factor-values | factor = compared variable, same values as its characteristic, never all sentinels, never a plex/batch tag | `design.hollow`, `design.uniform` |
| replicates-batches | biological vs technical replicate, MS batch encoded | sdrf_design |
| tolerances | precursor vs fragment tolerance, units | — |
| iodotmt-labels | iodoTMT and other label names from the PRIDE label terms | `label.*` where one fits |

The builder checks each row of this table against the spec before writing the card; a card whose rule
cannot be confirmed in the spec is dropped, not invented.

### 3. Matcher (pipeline): `bin/sdrf_patterns.py`

```text
sdrf_patterns.py --cards DIR [--sdrf F] [--record pride.json] [--files files.json]
                 [--settings sheet.json] --out patterns.md [--max-cards 4] [--max-chars 6000]
```

- Reads every card's front matter from `DIR` (`$SDRF_SKILLS_ROOT/skills/sdrf-annotate/references/patterns`).
- Builds facts from whatever inputs are given: label classes and modification names and column names from
  the SDRF (baseline in refine, draft in revise), quantification method and label terms from the PRIDE
  record, run file names from the file list, search settings from the sheet when present.
- A card matches if any trigger matches. Matching cards are ordered by priority, then id; at most
  `--max-cards` cards and `--max-chars` characters are written (whole cards only).
- Output `patterns.md`: a heading "Patterns that apply to this dataset", one line saying the rows show
  structure and their values belong to the named source dataset, then the card bodies. With no match it
  writes a one-line "No pattern cards apply." Never fails the task (same contract as `sdrf_sheet.py`).
- Pure Python, standard library plus the YAML parser already in the image; no network, no model.

### 4. Injection points

- **Annotate:** `sdrf_sheet.py` appends the `patterns.md` content as a section headed "Patterns that apply"
  after "Similar SDRFs" and before the raw-file section that `sdrf_qc.py` appends (no fixed section number);
  the existing prompt already tells the agent to read the sheet first. There is no SDRF yet, so only the
  record, file-name and search-setting triggers can match here. The sheet's 12,000-character
  render cap is raised by the pattern block's size, so cards never squeeze out the methods excerpt.
- **Refine:** a new plain (non-agent) process before SDRF_REFINE fetches the PRIDE record and file list
  (`sdrf-tools fetch`) and runs the matcher on them plus the frozen baseline. The record matters most here:
  the commonest refine defect is a baseline that says label free while the record says TMT or SILAC, which
  baseline-only matching would miss. If the fetch fails, the matcher runs on the baseline alone. The
  `patterns.md` is staged into SDRF_REFINE as a new optional input, and the instruction gains one line:
  read `patterns.md` before auditing the baseline.
- **Revise:** `patterns.md` built from the draft SDRF is staged the same way.
- **Checks:** every finding gets a stable id (`label.bare-silac`, `label.reagent-position`,
  `label.terminus-in-ta`, `design.hollow`, `design.uniform`, ...). `sdrf_design` and `sdrf_channel` already
  have kinds; `sdrf_label.position_problems` returns plain strings today and gains ids. Each finding whose id
  appears in a card's `check:` ends with `(pattern card: <card id>)`.
- **Checks to revise:** today `<pxd>.checks.md` reaches only the reviewer; SDRF_REVISE gets the review, not
  the checks. SDRF_REVISE gains `checks.md` as an optional input, so the card ids arrive deterministically
  rather than only when the reviewer copies them. The revise instruction says to open a named card at
  `$SDRF_SKILLS_ROOT/skills/sdrf-annotate/references/patterns/<id>.md`.

### 5. Tests

- sdrf-skills: a test that every card parses, has the required keys and sections, `id` equals the file
  name, body under 1,500 characters, and the `## Correct` block passes `parse_sdrf validate-sdrf` once
  padded to a minimal valid table (or, if padding is impractical, its modification and label values pass
  the validator's per-column checks).
- Pipeline CI today runs only nf-test; the PR adds a pytest job for `tests/python`. It reads the cards from
  a checkout of sdrf-skills at the commit the image pin names, so the card tests run against the same
  cards the runs use.
- Pipeline: matcher unit tests (trigger kinds, OR logic, priority and caps, no-match text, missing inputs);
  for each card with a `check:`, the linked check passes its correct rows and flags its mistake rows,
  reading the cards from the pinned sdrf-skills bundle.

### 6. Rollout and measure

1. sdrf-skills PR with the cards, README index, the skill's one-line link to the index, and the card tests.
2. Pipeline PR with the matcher, injection, check ids and card ids, tests, the bumped sdrf-skills image pin
   (`docker/Dockerfile`), the rebuilt runner image pin (`conf/base.config`), and the skill copies in
   `modules/local/*/skills/sdrf-annotate` re-synced from sdrf-skills so the agents also see the index link.
3. A/B on the same datasets with cards on and off (a `--pattern_cards` parameter, default on after the
   A/B): the 16 refix4 datasets plus the rejected pilot datasets. Success: fewer reviewer rejections and
   fewer check findings for carded patterns, no drop in PASS rate, no rise in run time beyond 5 %.

## Constraints

- Only EBI-hosted DeepSeek models in runs; the change adds no model calls.
- Public text (cards, PRs) names datasets by accession only; no cluster, path or job names.
- Cards must agree with the specification and sdrf-pipelines validation.

## Left to the builder

- Exact regexes for `file_words` and the label-class mapping (reuse `sdrf_sheet.label_class` and
  `sdrf_label` helpers rather than new ones).
- Which approved datasets supply each card's rows.
- How the refine and revise tasks receive the cards directory (from the image bundle or a staged copy),
  following how `sdrf_sheet.py` gets its inputs.
