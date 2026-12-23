# bigbio/sdrf-agentic-annotator: Output

The pipeline writes all files to `--outdir`.

```
<outdir>/
├── summary.tsv
├── escalation_summary.tsv
└── <PXD>/
    ├── <PXD>.sdrf.tsv
    ├── <PXD>.evidence.json
    ├── <PXD>.validation.txt
    ├── <PXD>.report.md
    ├── <PXD>.review.json
    ├── <PXD>.provenance.json  the provenance record up to the first review
    ├── <PXD>.coverage.json
    ├── samples.tsv
    ├── technical.tsv
    ├── runs.tsv            only if the agent wrote file-specific values
    ├── evidence/
    ├── final/              only if the last review passed (annotate mode)
    │   ├── <PXD>.sdrf.tsv  the passing SDRF with `NT=sdrf-agentic-annotator;VV=v<version>` as its annotation tool and its samples named `<PXD>-Sample-<n>`
    │   ├── <PXD>.evidence.json          the evidence manifest of the reviewed SDRF, unchanged
    │   ├── <PXD>.provenance.json        the provenance record, ending with the stamp entry
    │   ├── <PXD>.stamp_validation.txt   the `parse_sdrf validate-sdrf` output for that file
    │   ├── <PXD>.provenance_check.txt   the `sdrf-tools provenance check --require-review --evidence` output for that file
    │   └── <PXD>.sample_names.tsv       the original name of each sample next to its `<PXD>-Sample-<n>` name
    ├── revised/            only if the first review failed and --revise is true
    │   ├── <PXD>.sdrf.tsv
    │   ├── <PXD>.evidence.json
    │   ├── <PXD>.validation.txt
    │   ├── <PXD>.revision.md
    │   ├── <PXD>.coverage.json
    │   ├── <PXD>.review.json
    │   ├── <PXD>.provenance.json  the provenance record up to this review
    │   ├── samples.tsv
    │   ├── technical.tsv
    │   └── runs.tsv        only if there is one
    └── revised_2/          only with --max_revise 2, if the review in revised/ failed too
        └── ...             the same files as revised/
```

| File                           | Content                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| ------------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `summary.tsv`                  | One row per PXD of the samplesheet: `initial_verdict`, `final_verdict` (`PASS`, `LOW_CONF` or `FAIL`; a PASS report that the provenance record holds as a FAIL is a `FAIL`; `NO_REVIEW` when the re-review of a revised SDRF did not finish; `NO_SDRF` in both columns for a PXD that never reached its first review, because a step failed and was skipped or the PXD was skipped on purpose), `revised` (`true` or `false`), the final review's `confidence` (`-1.0` if it gave none), `coverage` (a fraction, `unverifiable` if PRIDE could not be reached, or `n/a`) and `final_output` (see below).                                                                                                                                                                           |
| `escalation_summary.tsv`       | Tiered escalation routing and monotonic regression-guard record per PXD: `initial_verdict`, `initial_confidence`, `initial_uncertainties`, `escalated`, `trigger_reason` (`fail`, `review_refused` for a PASS report that the provenance record holds as a FAIL, `low_conf`, `uncertainties`, `low_conf+uncertainties` or `none`), `rounds_run`, `chosen_stage` (`initial`, `revised`, `revised_2`, `fallback_initial`, `fallback_revised` or `no_review`), `final_verdict`, `final_confidence`, `final_uncertainties` and `final_coverage`. |
| `<PXD>.sdrf.tsv`               | The validated SDRF.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| `<PXD>.evidence.json`          | The evidence manifest: a source for each value.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| `<PXD>.validation.txt`         | Each validation command, its output and its exit code. The reviewer receives this file.                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `<PXD>.report.md`              | What the agent annotated, the review status (`REVIEW_PENDING_EXTERNAL`) and the open items.                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `<PXD>.coverage.json`          | The `coverage` block of `sdrf-tools audit-existing --json`: `deposited_runs`, `annotated_runs`, `matched_runs`, `fraction`, `missing` and `invented`. If PRIDE cannot be read, it has `fraction: null` and an `error`.                                                                                                                                                                                                                                                                                                                       |
| `samples.tsv`, `technical.tsv` | The tables that `sdrf-tools build` turns into the SDRF. The revise agent edits these, not the SDRF. `runs.tsv`, when the agent wrote one, holds the values that differ between the runs of one source; it is published and passed to the revise agent with them.                                                                                                                                                                                                                                                                             |
| `evidence/`                    | The project record from `sdrf-tools fetch` that the evidence manifest cites.                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| `<PXD>.review.json`            | The independent review report, in the schema of the `sdrf-adversarial-review` review contract.                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| `revised/<PXD>.revision.md`    | Each review finding, and what the revise agent changed for it or why it did not.                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| `<PXD>.provenance.json`        | The provenance record: one entry per step that produced, reviewed or changed the SDRF, with its content digest before and after (see [Provenance record](#provenance-record)).                                                                                                                                                                                                                                                                                                                                                               |

Use the SDRF in the last revise folder (`revised_2/`, else `revised/`) when it exists. The pipeline logs one warning listing the PXDs whose final verdict is not `PASS`, and one for `LOW_CONF`.

`final/` holds the files of a pull request to bigbio/sdrf-annotated-datasets: `<PXD>.sdrf.tsv`,
`<PXD>.evidence.json` and `<PXD>.provenance.json`. The stamp step checks that it changed only
`source name` and `comment[sdrf annotation tool]`, then runs the two checks of that repository's CI on
the stamped file: `parse_sdrf validate-sdrf` and `sdrf-tools provenance check --require-review --evidence`.
If the stamp changed another column or either check fails, the task fails and is skipped: the PXD has no
`final/` folder, and the run log shows the failed `SDRF_STAMP` task with the check's output (the
execution report and trace in `pipeline_info/` list it too; the failed check's output is not published).
The other PXDs carry on. The `final_output` column of `summary.tsv` (and `refine_summary.tsv`) says what
each PXD got, and the pipeline logs a warning listing the PXDs whose stamp step failed;
`--exit_on_review_fail` counts them as not passed:

| `final_output`      | Meaning                                                                                                                                     |
| ------------------- | ------------------------------------------------------------------------------------------------------------------------------------------- |
| `stamped`           | `final/` holds the stamped SDRF, its evidence manifest and its provenance record, which passed the check.                                   |
| `stamped_unchecked` | `final/` holds the stamped SDRF and its evidence manifest; the image's `sdrf-tools` has no provenance command (see below), so no record.    |
| `failed`            | The SDRF passed review but the `SDRF_STAMP` task failed: no `final/`.                                                                       |
| `none`              | Not stamped: the last review did not pass, or refine mode kept the existing SDRF.                                                           |
| `skipped`           | Refine mode skipped the PXD before any agent ran (`chosen` `skipped`): this run did not look at it, and a `final/` folder is kept as it is. |

A provenance command that the image has but that fails is `failed`, not `stamped_unchecked`. `stamped_unchecked`
is only logged as a warning, also with `--exit_on_review_fail`: it is what an image built before
bigbio/sdrf-skills#244 gives every passing PXD. When a run reuses an `--outdir`, it retires what an earlier run left
next to files it replaces, with a warning each: a folder that this run publishes files in without a record
(`<PXD>/` in refine mode, unless it keeps an existing SDRF with a published record, or when the first review did not run, `final/` without a record, a revise folder whose
review did not run or wrote no record) loses its `<PXD>.provenance.json`, and a PXD whose `final_output` is
`failed` or `none` loses its whole `final/` folder, so the folder never contradicts `summary.tsv`. A `final/`
folder that holds an input of the run (a `ref_sdrf` or `ref_dir` of the samplesheet, or the published record
next to a `ref_sdrf`) is kept, with a warning, and so is the `final/` folder of a PXD that refine mode skipped.
This includes a folder that holds a symbolic link named as an input, and one that a file in a `ref_dir`
links into. The run reads a `ref_dir` with its linked folders, so a file in a linked folder that links into `final/`
keeps it too. Only paths are compared, so a file that cannot be opened does not matter. While a `ref_dir` of
the samplesheet cannot be read in full (a folder in it that cannot be listed, a loop of linked folders, or
more than 100,000 entries), the run cannot tell whether a record or folder holds an input, so it keeps every
stale record and `final/` folder, with a warning that names the `ref_dir` and the reason. A record or folder that resolves outside `--outdir` (a `<PXD>/` folder that is a symbolic
link to another place) is never deleted: it is kept, with a warning.
The published record of a `ref_sdrf` is never deleted either: when a refined SDRF is published over a `ref_sdrf`
in `<PXD>/`, the record next to it is kept, with a warning, and describes the replaced SDRF, not the refined one
(the refined SDRF's record is in `final/`). Keep a `ref_sdrf` out of `--outdir` to avoid this. A file or folder that cannot be deleted is
logged as an error, to be removed by hand. Two runs that share an `--outdir`
at the same time are not supported: a run retires files without knowing which run published them, so it can
delete what the other run has just published for the same PXD. Give concurrent runs their own `--outdir`.

`final/` of annotate mode is a new dataset: its record starts with the `annotate` entry. For a PXD that
bigbio/sdrf-annotated-datasets already has, the CI of a pull request that replaces the published SDRF
checks the record against the published file (`--base-sdrf`, and `--base-record` when it has a record),
and this record fails that check. Use refine mode to update a published SDRF: its record starts from the
published file, and the stamp step runs the check with the existing SDRF and its published record as
`--base-sdrf` and `--base-record`, as that CI does.

### Provenance record

`<PXD>.provenance.json` is the append-only record of bigbio/sdrf-skills (`sdrf-tools provenance`,
schema `provenance-record`). The pipeline writes it in plain processes after each step, with
`sdrf-tools provenance append`; the agents do not write it. Each entry has the content digest of the
SDRF before and after the step:

| Step            | Entry                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| --------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| annotate        | `annotate` by the agent `sdrf-annotate` (producer). The model is `--annotate_model`, else `--model`, and the effort `--annotate_effort` (left out when not set); the version is the pipeline's.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| review          | `review` by the agent `sdrf-adversarial-review` (reviewer, model `--review_model`, else `--model`, effort `--review_effort`), with the verdict, independence and findings of the review report (a report in a markdown code fence is passed as the JSON inside it). If `sdrf-tools` refuses the report (not the review-report schema, its `artifact_sha256` is not the SDRF's digest, or it is not independent), the entry is a `FAIL` whatever the report says, with the report's findings, independent only if the report says so, and a note with the reason and the report's own verdict: a refused report never counts as a passing review. The pipeline routes and summarises the review by the verdict of this entry, so a refused PASS gets a revise round (`trigger_reason` `review_refused`) and is a `FAIL` in `summary.tsv`; the revise agent is told that the report was refused and why, and to change the SDRF only where a finding points to a real problem. A recorded PASS is likewise trusted when the pipeline cannot read the report itself. |
| revise          | `revise` by `sdrf-annotate` (producer), with the columns and cells changed from the reviewed SDRF. The model and effort are those of the round: `--escalate_model` (else `--annotate_model`, else `--model`) and `--escalate_effort` in round 1, `--escalate_2_model` (else the round-1 model) and `--escalate_2_effort` (else `--escalate_effort`) in round 2. It addresses every finding of the failed review without a resolution: the revise agent reports what it did per finding only in `<PXD>.revision.md`, so the record says each finding was acted on, never that it was fixed. A revise that left the SDRF unchanged gets no entry (`sdrf-tools` refuses a changing step that changed nothing; the task output says so): the next review is appended alone and, if it passes, addresses those findings instead, as the same content passed an independent review. After a failed review they stay open, and the next revise that changes the SDRF addresses the findings of every review since the content last changed.                              |
| stamp           | `stamp` by the pipeline `sdrf-agentic-annotator` (maintainer), with the changed columns (`source name`, `comment[sdrf annotation tool]`) and cells. The evidence manifest stays bound to the reviewed content.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| refine          | The published record of the existing SDRF (`<stem>.provenance.json` next to `ref_sdrf`, or fetched from bigbio/sdrf-annotated-datasets with it: the listing, the SDRF and the record come from one commit) is continued, as that repository's CI requires (`--base-record`). A PXD whose published record does not end with the existing SDRF's digest, cannot be read as JSON, or belongs to an existing SDRF with CR line endings is skipped with an error before any agent runs (`chosen` `skipped` in `refine_summary.tsv`), since the stamp step's check would fail its refined SDRF; fix or remove that record, or run the PXD without `--refine`. Without a published record, the record starts with an `import` of the existing SDRF by the pipeline (maintainer). Then `annotate` by `sdrf-annotate` with the cells the refine agent changed, or no entry when the refined SDRF is the existing one unchanged. The review of the existing SDRF is not recorded.                                                                                          |
| review-existing | `import` of the SDRF in `ref_dir` by the pipeline (maintainer), then its reviews. A `<PXD>.provenance.json` in `ref_dir` is not continued.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |

The model and effort of each agent entry are the settings that `conf/base.config` gives the agent process of
that stage (`stageModel` and `stageEffort`; a unit test keeps the two in step), not values that the agent
runtime reports: a custom config that sets another model for an agent process is not reflected in the record.

The `sdrf-tools` of an image built before sdrf-skills `sha-16421b6` reads an SDRF with only CRLF folded, so it
cannot diff one whose rows end in a lone CR; the pinned image's `sdrf-tools` folds a lone CR like CRLF
(bigbio/sdrf-skills#247). So that every runner image gives the same record, before its first review, such an SDRF (from the annotate, refine or revise agent, the SDRF that review-existing mode reads,
or the existing SDRF of refine mode when it has no published record) is rewritten with LF line endings under
the same name (`SDRF_LINE_ENDINGS`). The reviewed and published files and every digest in the record are then
those of the LF content. An evidence manifest whose `artifact_sha256` is the digest of the original bytes
gets a copy bound to the LF content; a manifest bound to anything else is used as it is. Every other SDRF is
used as it is.

For the existing SDRF of refine mode, the record then starts with an `import` of the LF copy, and the stamp
step checks it against that copy. The dataset CI checks it against the published file with CR line endings:
it accepts the record because its sdrf-tools (bigbio/sdrf-skills#247) folds a lone CR like CRLF, so both files
have one digest and the same rows. An existing SDRF with lone CR line endings and a published record is still
skipped: its bytes must stay as its record describes them, the pipeline's own digests (`sdrfDigest` and
`bin/sdrf_provenance.py`) fold only CRLF, and an image built before `sha-16421b6` (set in a custom config) could
not diff it, so its stamp step would fail after every agent of the PXD has run.

After `SDRF_LINE_ENDINGS`, the SDRF of the annotate, refine and revise agents declares SDRF 2.0.0 before
its review (`SDRF_DECLARE`, `bin/sdrf_declare.py`): a 1.x `comment[sdrf version]` (or a missing one) becomes `v2.0.0`, a
core template (base, sample-metadata, ms-proteomics) declared at 1.x becomes v2.0.0 while every other template
keeps its version, and the lesSDRF column `comment[tool metadata]` becomes `comment[sdrf annotation tool]`.
If both columns exist, the legacy value fills each row where `comment[sdrf annotation tool]` is empty,
`not available` or `not applicable`, and the legacy column goes. The agent's entry (`annotate`, or `revise` with the cells changed) and the review then cover these cells, and an
evidence manifest bound to the agent's bytes gets a copy bound to the declared content. In that copy a claim
whose `scope` is on `comment[tool metadata]` loses its scope: `sdrf-tools manifest-scope` would find no such
column, and it refuses a scope on `comment[sdrf annotation tool]`. The agent's `<PXD>.validation.txt` is of the
SDRF before this change, so the review gets, and the folder publishes, a copy with the output and exit code of
`parse_sdrf validate-sdrf` on the declared SDRF appended. The stamp cannot make
this change: `sdrf-tools` refuses a `stamp` entry that changes any column but `source name` and
`comment[sdrf annotation tool]`. An existing SDRF (the baseline of refine mode, the SDRF of review-existing
mode) is not changed, as its import entry and published record describe its bytes. Nothing else is migrated:
other 1.x forms (renamed columns, `TA=['C']`) are left to the agents. `sdrf-tools structure` in the review's
checks reports them (`legacy-format`) with an image built on sdrf-skills `sha-16421b6` or later, such as the
image pinned in `conf/base.config` (below).

The runner image pinned in `conf/base.config` is built on sdrf-skills `sha-16421b6`. Its
`sdrf-tools provenance` (bigbio/sdrf-skills#244, entry version 2 from bigbio/sdrf-skills#251) writes records
with `schema_version` 2, which the `sdrf-tools` of an image built on sdrf-skills `sha-91cffce` refuses: it cannot
continue or check them. To roll the runner image back, use one whose `sdrf-tools` reads version 2 (built on
`sha-16421b6` or later); the dataset CI needs the same to check a record this image wrote. With an image built
on a bundle without `sdrf-tools provenance`, such as sdrf-skills `sha-2425028`, the pipeline writes no record: each provenance step logs a warning in its
task output, `final/` has no `<PXD>.provenance.json`, and `<PXD>.provenance_check.txt` says the check
was skipped.

### Refine mode

With `--refine`, the output differs:

```
<outdir>/
├── refine_summary.tsv
└── <PXD>/
    ├── <PXD>.refine_verdict.json     ← chosen SDRF, verdicts/confidence/coverage for both
    ├── <PXD>.sdrf.tsv                ← either the refined SDRF (accepted) or the existing one (kept)
    ├── <PXD>.evidence.json           ← evidence manifest of the chosen SDRF
    ├── <PXD>.review.json             ← review of the chosen SDRF
    ├── <PXD>.coverage.json           ← coverage precheck of the chosen SDRF
    ├── <PXD>.provenance.json         ← only for a kept existing SDRF with a published record: that record
    └── final/                        ← only if the refined SDRF was accepted: stamped as in annotate mode
```

| File                                                              | Content                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| ----------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `refine_summary.tsv`                                              | One row per PXD: `baseline_verdict`, `refined_verdict` (`n/a` if no refined review was produced), `chosen` (`refined`, `baseline`, or `skipped` for a PXD skipped before any agent ran, whose `<PXD>.refine_verdict.json` gives the reason), coverage (`unverifiable` if PRIDE could not be read) and confidence for each version, `final_verdict` (the verdict of the chosen SDRF, `LOW_CONF` for a PASS below `--confidence_gate`, `SKIPPED` for a skipped PXD, `NO_SDRF` with chosen `none` for a PXD whose baseline never reached a review; `--exit_on_review_fail` counts both as not passed) and `final_output` (as in `summary.tsv`). |
| `<PXD>.refine_verdict.json`                                       | The full decision: `chosen`, `reason`, and the `baseline`/`refined` `verdict`, `confidence` and `coverage`.                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| `<PXD>.sdrf.tsv`                                                  | The chosen SDRF — the refined one if the gate accepted it (`chosen: refined`), otherwise a copy of the existing SDRF as it was given or fetched (`chosen: baseline`). An existing SDRF with lone CR line endings and no published record is reviewed and kept as its LF copy (see [Provenance record](#provenance-record)): same cells, other bytes.                                                                                                                                                                                                            |
| `<PXD>.evidence.json`, `<PXD>.review.json`, `<PXD>.coverage.json` | The evidence manifest, review report and coverage precheck of the chosen SDRF. For a kept baseline, the evidence manifest was written by the refine agent.                                                                                                                                                                                                                                                                                                                                                                                                      |
| `<PXD>.provenance.json`                                           | For a kept existing SDRF (`chosen: baseline`) that has a published provenance record: that record, unchanged. It ends with the kept SDRF's digest (checked before any agent ran). Otherwise there is no record here, and one that an earlier run left is deleted.                                                                                                                                                                                                                                                                                               |

The version that was not chosen, with its manifest, coverage and review, stays in the run's
work directory. `chosen: baseline` means the existing SDRF was kept because the refined version
was not strictly better.

### Pipeline information

`<outdir>/pipeline_info/` holds the Nextflow execution report, timeline, trace and DAG of each
run. The trace and the report show the run time of each agent task. `software_versions.yml`
records the versions of `sdrf-skills-tools` and `sdrf-pipelines`, the runner image digest, the
agent model and provider, and the Nextflow and pipeline versions.
