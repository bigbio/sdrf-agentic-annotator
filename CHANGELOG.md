# bigbio/sdrf-agentic-annotator: Changelog

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## v0.1.0dev - [unreleased]

[#16](https://github.com/jonasscheid/nf-agent-sdrf/pull/16), [#17](https://github.com/jonasscheid/nf-agent-sdrf/pull/17)

### `Added`

- The runner image takes the sdrf-skills bundle from `ghcr.io/bigbio/sdrf-skills:sha-16421b6` (`sha256:5f26ab8d`). Its `sdrf-tools provenance` writes entry version 2 (bigbio/sdrf-skills#251): a changing entry diffed against the SDRF before it (in this pipeline the revise entries) records the changed values (column, old and new value, cells) and can record a reason for them, and the record has `schema_version` 2. The stamp entry, whose columns the pipeline gives itself, records the reason `rule: stamp` but no values. The `sdrf-tools` of `sha-91cffce` refuses such a record. The revise entries of `SDRF_PROVENANCE` record the changed values without reasons, which `provenance check` notes and `provenance summary` counts as unrecorded. The bundle also has `sdrf-tools completeness` (bigbio/sdrf-skills#250), and `sdrf-tools` folds a lone CR like CRLF in the content digest and when it reads an SDRF (bigbio/sdrf-skills#247). `sdrf-tools structure` now also reports SDRF 1.x and lesSDRF forms (`legacy-format`: a 1.x `comment[sdrf version]`, a core template declared at 1.x, columns that 2.0.0 renamed, keys written as a python list) and reserved words that are not lowercase (bigbio/sdrf-skills#252). `sdrf-tools fix` rewrites the python lists and the case of reserved words, column names and accession prefixes, and reports a 1.x version or core template declaration without changing it. So the deterministic checks of the review list these for an SDRF that declares `v1.1.0`. `conf/base.config` keeps pinning the previous runner image until the image built from this change is published; a follow-up updates the digest there. The skills in `modules/local/*/skills/` are at `16421b6` too: `sdrf-annotate` (from `855370a`) with the pipeline's own additions kept (the `label` default and the study-design paragraph in `SKILL.md`), and `sdrf-adversarial-review` (from `ae52a68`). The annotate skill now has the SDRF 2.0.0 declarations and the 1.x legacy forms, the pattern cards in `references/patterns/`, `references/provenance.md` and `references/template-completeness.md`; the review skill gets the evidence digest from `sdrf-tools digest`, runs `sdrf-tools structure` among its checks and always writes a report.
- SDRF 2.0.0 declarations: the SDRF of the annotate, refine and revise agents goes through `SDRF_DECLARE` (`bin/sdrf_declare.py`) before its review. A 1.x or missing `comment[sdrf version]` becomes `v2.0.0`, a core template (base, sample-metadata, ms-proteomics) declared at 1.x becomes v2.0.0 in `comment[sdrf template]` while other templates keep their version (`human` v1.1.0), and `comment[tool metadata]` becomes `comment[sdrf annotation tool]` (with both columns, the legacy value fills the rows where the 2.0.0 column is empty, `not available` or `not applicable`); an evidence manifest bound to the agent's bytes is bound to the declared content. The change is part of the agent's provenance entry and is reviewed: the stamp cannot make it, as `sdrf-tools provenance` refuses a `stamp` entry that changes other columns than `source name` and `comment[sdrf annotation tool]`. Existing SDRFs (the refine baseline, review-existing mode) are not changed. The agent prompts ask for the 2.0.0 declarations, let refine move the baseline's 1.x forms without a source, and tell the agents to skip the skill's provenance append, which the pipeline does itself. The stamp adds `comment[sdrf annotation tool]` before the first `factor value[...]` column when the SDRF has no `comment[sdrf template]` column, instead of after the factor values.
- Pattern cards: the agents get the sdrf-skills pattern cards (worked examples of the patterns most often written wrong) that match each dataset. `bin/sdrf_patterns.py` matches them without a model on the SDRF, the PRIDE record, the run file names and the search settings, and writes at most 4 cards. Annotate gets them after the evidence sheet, refine from a new SDRF_PATTERNS step on the baseline and the record, and revise from SDRF_COVERAGE together with the checks, which it did not see before. Check findings get stable ids (`label.reagent-position`, `design.hollow`, ...), and a finding that a card explains names it. Turn it off with `--pattern_cards false`.
- Provenance record: the pipeline writes `<PXD>.provenance.json` (bigbio/sdrf-skills#244, `sdrf-tools provenance append`) in plain processes, not the agents. `SDRF_PROVENANCE` runs after each review and appends the entry of the step that produced the reviewed SDRF (`annotate`; `revise` with the cells changed and the findings of the failed review it addresses, without a resolution, since the revise agent reports them only in prose; `import` in review-existing mode, which does not continue a record found in `ref_dir`; `annotate` in refine mode, continuing the published record of the existing SDRF when it ends with that SDRF, or after an `import` of the SDRF when it has no published record; a PXD whose published record cannot be continued is skipped before any agent runs, see below), then the `review` entry from the review report. A revise or refine that left the SDRF unchanged gets no entry, as `sdrf-tools` refuses one; a passing review of that content then addresses the open findings of the earlier reviews. A report that `sdrf-tools` refuses (schema, `artifact_sha256`, independence) is recorded as a `FAIL`, so it never counts as a passing review. `SDRF_FETCH_BASELINE` also downloads the published `<PXD>.provenance.json`, and a record next to `ref_sdrf` is used the same way. Each agent entry names the model and thinking effort that the per-stage routing gave its stage (`stageModel`/`stageEffort`, which mirror `conf/base.config`): `--annotate_model`/`--annotate_effort` for annotate and refine, `--escalate_model`/`--escalate_effort` for revise round 1 and `--escalate_2_model`/`--escalate_2_effort` for round 2 (each falling back as the routing does), `--review_model`/`--review_effort` for reviews; no effort when the stage has none. The routing, the regression guard, the refine gate and the summaries read each review with the verdict its record holds, so a refused PASS gets a revise round (`trigger_reason` `review_refused`) and is a `FAIL` in `summary.tsv`. The record travels with the review records and is published next to each review; a run that publishes a folder without one deletes the record an earlier run left there.
- `SDRF_STAMP` checks that the stamp changed only `source name` and `comment[sdrf annotation tool]` (`bin/sdrf_provenance.py stamp-check`) and fails the task otherwise, appends a `stamp` entry, and runs `sdrf-tools provenance check --require-review --evidence` on the stamped file. `final/` now holds `<PXD>.sdrf.tsv`, `<PXD>.evidence.json` (unchanged, bound to the reviewed content) and `<PXD>.provenance.json`, the files that the CI of bigbio/sdrf-annotated-datasets requires, plus `<PXD>.provenance_check.txt`. A failed check fails the task, which is skipped like a failed validation: the PXD gets no `final/`, `summary.tsv` and `refine_summary.tsv` show it in the new `final_output` column (`stamped`, `stamped_unchecked`, `failed`, `none`), the pipeline logs a warning, and `--exit_on_review_fail` counts it as not passed. `final/` of annotate mode is valid for a new dataset only: replacing a published SDRF needs refine mode, whose record starts from the published file.
- The provenance steps run only when `sdrf-tools` has the `provenance` command (`bin/sdrf_provenance.py supported`). An image without it (sdrf-skills `sha-2425028` and older) skips them with a warning, `<PXD>.provenance_check.txt` says so, and `final_output` is `stamped_unchecked` (a warning at the end of the run, not a failure with `--exit_on_review_fail`). A provenance command that is there but fails fails the stamp step (`failed`).
- Refine mode lists and downloads the published SDRF and its record at one commit of bigbio/sdrf-annotated-datasets (`SDRF_DATASETS_TREE` resolves the commit and lists its tree once per run through api.github.com, two requests whatever the number of PXDs, with `GITHUB_TOKEN` in an `Authorization` header when the task's environment has it, and retried after 30, 60 and 90 seconds; the downloads use raw.githubusercontent.com; the listing no longer uses `sdrf-tools curated`), and the stamp step checks the refined record against them (`--base-sdrf`, `--base-record`), as the dataset CI does. A PXD that has no SDRF in the listing (or several, none named `<PXD>.sdrf.tsv`), or whose published record cannot be continued (it does not end with the existing SDRF, is not JSON, or the SDRF has CR line endings), is skipped with an error before any agent runs; its `refine_summary.tsv` row says `chosen` `skipped`, `final_verdict` `SKIPPED` (counted by `--exit_on_review_fail`) and `final_output` `skipped` (an earlier run's `final/` folder of the PXD is kept), and its `refine_verdict.json` gives the reason.
- An SDRF whose rows end in a lone CR gets LF line endings before its first review (`SDRF_LINE_ENDINGS`), as `sdrf-tools` cannot diff it, and an evidence manifest bound to the original bytes is bound to the LF copy; the stamp drops blank lines, unless it changes no cell (then the reviewed bytes are kept).
- The revise agent is told when a passing review report was refused by `sdrf-tools`, and why (`trigger_reason` `review_refused: <reason>`). A recorded PASS is trusted when the pipeline cannot read the report.
- A run that reuses an `--outdir` deletes the provenance record an earlier run left in a folder that it publishes without one (including the top-level folder in refine mode), and the `final/` folder of a PXD whose `final_output` is `failed` or `none`, unless that folder holds a `ref_sdrf` or `ref_dir` of the samplesheet. The published record of a `ref_sdrf` is never deleted. In refine mode, a kept existing SDRF is published with its published provenance record, so a run that keeps `<outdir>/<PXD>/<PXD>.sdrf.tsv` no longer deletes the record of those bytes.
- Container tests (`--tag container`) run in CI; only the earlier pinned image without `sdrf-tools provenance` (`sha256:3fbbf223`) may skip the record in them.
- Per-stage model and thinking-effort routing (`--escalate_model`, `--escalate_2_model`, `--annotate_effort`, `--review_effort`, `--escalate_effort`, `--escalate_2_effort`), cross-family review check (`--require_cross_family_review`), selective uncertainty escalation (`--escalate_below_confidence`, `--escalate_on_uncertainty`), non-regressing revision selection (`chooseNonRegressing`), and `escalation_summary.tsv`.
- `bin/sdrf_label.py` flags a labelling reagent (TMT, iTRAQ, or dimethyl when the label column has dimethyl channels) declared on residues with `PP=Any N-term` in one cell, e.g. `NT=Dimethyl;TA=K;PP=Any N-term`: both conversions read it as lysine at a peptide N-terminus only (OpenMS `Dimethyl (N-term K)`), so labelled lysines inside peptides are not searched. `TA=K,N-term`, or `TA=K` and `PP=Any N-term` in separate columns, pass. The hollow-factor message now reads `not available or not applicable on every row`.
- `bin/sdrf_design.py` flags a hollow factor, one that is `not available` or `not applicable` on every row, and blocks the review on it. Such a factor no longer satisfies the uniform check, which an agent could clear by adding one. 8 of 59 refined SDRFs in a paper-first pilot carried one.
- `bin/sdrf_label.py` flags SILAC heavy or medium channels when no `Label:` modification is declared: the sdrf-pipelines conversion then assumes Arg10 or Arg6, which searches the wrong label in a Lys8 study. Channels that name their isotopes pass.
- `bin/sdrf_label.py` flags a position written in `TA=` (`TA=Protein N-term`, `TA=Any N-term`, any case): the specification puts residues, or the Unimod site `N-term`/`C-term`, in `TA=` and the position in `PP=`. About 950 SDRFs this pipeline contributed to sdrf-annotated-datasets use the `TA=` form.
- `conf/base.config` pins the runner image built from main with the agent shell limits and `pdftotext` (`sha256:3fbbf223`).
- Agent shell limits: the runner image sets `BASH_ENV=/etc/agent-shell-limits.sh`, which runs each shell command an agent issues under a 15-minute CPU-time and a 45-minute wall-clock limit (`AGENT_CPU_SECONDS`, `AGENT_WALL_SECONDS`) and explains a stop. pi sets no limit, so one looping command held a refine task for hours. The image adds `pdftotext` (poppler-utils), and the agent prompts point to it instead of a self-written parser.
- Refine keeps a row for every deposited run the baseline annotates, blanks and QC runs included, since the gate rejects a refined SDRF with lower coverage.
- `conf/base.config` pins the runner image built from main with the sdrf-skills `sha-2425028` bundle (`sha256:fcb38013`).
- `conf/base.config` pins the runner image built from main with the sdrf-skills `sha-91cffce` bundle (`sha256:fe47cfa9`), so the provenance steps run and `final/` holds `<PXD>.provenance.json`.
- `SDRF_COVERAGE` runs `sdrf-tools fetch --no-paper` (sdrf-skills `sha-2425028` bundle): coverage needs only the PRIDE file list, so a Europe PMC outage no longer leaves it unmeasured and makes the refine gate keep the baseline.
- `bin/sdrf_label.py` takes dimethyl labelling from the record's quantification method and MaxQuant labels, and flags reagent modifications on the protein N-terminus only, a protein terminus in both `TA=` and `PP=`, and channel terms written as modifications.
- `conf/base.config` pins the runner image built from main with the sdrf-skills `sha-4732001` bundle (`sha256:16fd576b`).
- The runner image takes the sdrf-skills bundle from `ghcr.io/bigbio/sdrf-skills:sha-4732001`: SDRF-Proteomics 2.0.0 templates and `sdrf-pipelines>=2.0.0` (no placeholder technical replicate), `sdrf-tools channel-evidence`, keeping `technical.tsv` columns outside the templates, and the sample-identity and factor-value structure checks.
- `bin/raw_dissociation.py` reads the fragmentation method from the instrument method embedded in the deposited Thermo RAW files (an HTTP range request for the first 8 MB of one or two files), and `SDRF_PREFILL` adds it to `<PXD>.prefill.json` as `dissociation_method` with basis `raw`, its evidence and a confidence. The annotate agent is told to use it for `comment[dissociation method]` instead of `not available`. Several activation types in one method are reported as `ambiguous`.
- Samplesheet input with a list of PXD accessions, validated with nf-schema.
- `nextflow_schema.json` with input, output and agent parameters.
- `SDRF_REVISE`: one revision round when the review fails, followed by a second review.
- `summary.tsv` with the initial and final verdict of each PXD.
- `docker` and `test` profiles.
- `SDRF_PREFILL`: a non-agent step before the annotate agent. `bin/sdrf_prefill.py` turns the PRIDE record and file list from `sdrf-tools fetch` into `<PXD>.prefill.json` (organism, instrument, organism part, disease, enzymes from the sdrf-tools digest dictionary, labels, acquisition hints, run files, search-parameter files). Each value names its source and basis (`record`, `text` or `absence`). The agent starts from these facts and takes `comment[data file]` from the deposited run list. Turn it off with `--prefill false`.
- `SDRF_STAMP`: a non-agent step after the last review (annotate mode). For each passing SDRF, `bin/sdrf_stamp.py` sets `comment[sdrf annotation tool]` to `NT=sdrf-agentic-annotator;VV=v<version>` (the agents write `manual curation`, which is wrong for a model's output), and `parse_sdrf validate-sdrf`, the command CI of bigbio/sdrf-annotated-datasets runs, has to pass on the stamped file. The file is published as `<PXD>/final/<PXD>.sdrf.tsv`, ready to submit.
- GitHub Actions for linting, the runner image and the pipeline test.
- `SDRF_COVERAGE`: a deterministic, non-agent precheck that compares every
  `comment[data file]` in an SDRF with the deposited runs. Runs before every review
  (including each revise round) and is published as `PXD.coverage.json`.
- `confidence` (0..1) and `coverage` columns in `summary.tsv`, plus a
  `--confidence_gate` to flag low-confidence PASSes as `LOW_CONF` (still accepted).
- `--models_json` to add an OpenAI-compatible gateway as a pi provider.
- `--max_fetch_bytes`: the agents do not download remote files above this size.
- `singularity` and `apptainer` profiles: run the pi agent runner image under
  Singularity/Apptainer on an HPC cluster without root, with the same `--models_json`
  bind-mounting (`-B`) as the `docker` profile.
- `--refine` refine mode: takes the existing SDRF for each PXD (from an optional `ref_sdrf`
  path in the samplesheet, or fetched from bigbio/sdrf-annotated-datasets), re-annotates it
  seeded on that baseline, runs the same coverage + adversarial review on both, and only accepts
  the refined version if it is strictly better (verdict/confidence + coverage not worse);
  otherwise it keeps the original. Adds `SDRF_REFINE`, `SDRF_FETCH_BASELINE` and `REFINE_VERDICT`,
  `refine_summary.tsv` and `<PXD>.refine_verdict.json`.
- nf-tests for `PIPELINE_COMPLETION` and the refine acceptance rule in the unit test job, and a refine-mode pipeline test that runs on dispatch ([#17](https://github.com/bigbio/sdrf-agentic-annotator/pull/17)).
- Execution report, timeline, trace and DAG in `<outdir>/pipeline_info/`, and the nf-core institutional profiles ([#17](https://github.com/bigbio/sdrf-agentic-annotator/pull/17)).
- nf-core community files (`.nf-core.yml`, `CITATIONS.md`, `CODE_OF_CONDUCT.md`, contributing guide, issue and PR templates, prettier and pre-commit config) and a CI job that runs `nf-core pipelines lint` ([#17](https://github.com/bigbio/sdrf-agentic-annotator/pull/17)).
- `pipeline_info/software_versions.yml` from a `versions` topic, with the agent model and the runner image digest ([#17](https://github.com/bigbio/sdrf-agentic-annotator/pull/17)).

### `Changed`

- The runner image (`docker/Dockerfile`) builds on the sdrf-skills `sha-91cffce` bundle, which has `sdrf-tools provenance` (bigbio/sdrf-skills#244), the pattern cards (bigbio/sdrf-skills#237), the per-run acquisition and search evidence checks (bigbio/sdrf-skills#234), `manifest-scope` (bigbio/sdrf-skills#240) and the current SDRF-Proteomics spec and templates (`base`, `sample-metadata` and `ms-proteomics` 2.0.0, plus the new `ms-imaging` template). `conf/base.config` pins the image main built from it.
- `SDRF_STAMP` names the samples of a passing SDRF `<PXD>-Sample-<n>`. Each distinct `source name` gets the next number in the order it first appears, so the rows of one sample keep one name. The original names are published in `<PXD>/final/<PXD>.sample_names.tsv`.
- An agent task that still fails after its retries is skipped and logged instead of stopping the whole run, so one PXD with a persistent error (a lookup that keeps failing, an agent that never writes its outputs) no longer loses the batch. `--fail_fast` restores the old behaviour. A PXD whose re-review was skipped after a successful revise is reported as `NO_REVIEW` in `summary.tsv`, not as its initial FAIL, and a run in which no PXD finishes fails instead of ending with no summary. The retry delay is unchanged ([#12](https://github.com/bigbio/sdrf-agentic-annotator/issues/12)).
- `SDRF_ANNOTATE`, `SDRF_REVIEW` and `SDRF_REVISE` tell the agent where the sdrf-skills bundle is (`/opt/sdrf-skills`) and not to search the whole filesystem. On a cluster the agents ran `find /` for skill files whenever `sdrf-tools fetch` failed, and the search hung for tens of minutes on the shared filesystem. `SDRF_REFINE` already had this note.
- Documentation rewritten to make per-provider API keys clear: one `LLM_KEY` secret is
  delivered to the runner over RPC, and what its value must be depends on the provider type
  (a built-in provider key such as Google, or an OpenAI-compatible gateway token such as the
  EBI AI Gateway). Includes worked examples for both.
- Repository and manifest renamed from `jonasscheid/nf-agent-sdrf` to
  `bigbio/sdrf-agentic-annotator`.
- Runner image relocated from `ghcr.io/jonasscheid/nf-agent-sdrf:dev` to
  `ghcr.io/bigbio/sdrf-agentic-annotator:dev`; CI publishes the new path on merge
  (`.github/workflows/docker.yml` pushes to `ghcr.io/<repo>`).
- The runner image copies the bigbio/sdrf-skills bundle from `ghcr.io/bigbio/sdrf-skills:sha-5f5966b`
  instead of cloning it, and installs `sdrf-tools` and `parse_sdrf` at that image's package versions.
  It sets `SDRF_SKILLS_ROOT` and ships the `parse_sdrf` ontology cache for offline, non-root runs
  ([#11](https://github.com/bigbio/sdrf-agentic-annotator/pull/11)).
- Workflow outputs are copied, not linked, to `--outdir`.
- The runner image refuses `find /` (`docker/find-guard.sh`): on a cluster it blocks in uninterruptible I/O on GPFS/NFS for hours and stalls the agent task. The agent gets an error that points to the skills bundle and the task directory.
- bigbio/sdrf-skills `ebf95fb` in the runner image and the module skills, with curated uveal-melanoma cell lines.
- Refine mode reuses the sdrf-skills tools: `SDRF_FETCH_BASELINE` is a plain process that runs
  `sdrf-tools curated` instead of an agent, and fails when the PXD has no curated SDRF.
  `SDRF_REFINE` requests `existing annotation: fix` from the `sdrf-annotate` skill and links the
  skill of `SDRF_ANNOTATE` instead of a copy ([#8](https://github.com/bigbio/sdrf-agentic-annotator/pull/8)).
- An empty `ref_sdrf` in the refine samplesheet no longer stops the run with `file()` on an empty path.
- The pipeline needs Nextflow 26.10.3 or later. In 26.10.0, `-preview` does not stop when the script has workflow outputs.
- The reviewer now receives the coverage report and must record a `confidence` and
  fold the coverage/subset gate into its verdict (see the review contract).
- A final review `FAIL` is treated as a content outcome, not an infrastructure
  error: the pipeline publishes outputs, warns and completes normally unless
  `--exit_on_review_fail` is set. Genuine task/infra errors still auto-retry.
- `SDRF_ANNOTATE`, `SDRF_REVIEW` and `SDRF_REVISE` use the unattended mode, external-review hand-off and output contract of bigbio/sdrf-skills `5f5966b` instead of their own overrides. The reviewer receives `<PXD>.validation.txt` and `evidence/`; the revise agent edits `samples.tsv` and `technical.tsv` ([#9](https://github.com/bigbio/sdrf-agentic-annotator/pull/9)).
- `--revise` now takes a bounded `--max_revise` (default 1 preserves the current
  single-revise behaviour); additional revise rounds are statically unrolled.
- `SDRF_COVERAGE` runs `sdrf-tools fetch` and `sdrf-tools audit-existing --json` from
  `ghcr.io/bigbio/sdrf-skills:sha-1ea3d2f` instead of its own PRIDE query. `<PXD>.coverage.json` is the
  `coverage` block of that report. Its `fraction` counts deposited runs only, and Bruker `.d`/`.d.zip`
  names match ([#14](https://github.com/bigbio/sdrf-agentic-annotator/pull/14)).
- New parameters `--coverage_min`, `--subset_mode`, `--confidence_gate`,
  `--max_revise`, `--max_parallel` and `--exit_on_review_fail`.
- `SDRF_ANNOTATE` and `SDRF_REVISE` name the external-review hand-off and the status `REVIEW_PENDING_EXTERNAL` in their requests ([#17](https://github.com/bigbio/sdrf-agentic-annotator/pull/17)).
- `SCORE_SDRF` runs the coverage precheck and the review in both modes ([#17](https://github.com/bigbio/sdrf-agentic-annotator/pull/17)).
- `REVISE_SDRF` runs one revise round and `REVIEW_REVISE` runs the review and up to two revise rounds. Refine mode scores and revises the refined SDRF with them ([#17](https://github.com/bigbio/sdrf-agentic-annotator/pull/17)).
- `SUMMARISE_REVIEWS` and `REFINE_DECISION` are subworkflows in their own directories, and `REFINE_VERDICT` is a module ([#17](https://github.com/bigbio/sdrf-agentic-annotator/pull/17)).
- One workflow, `SDRF_AGENTIC_ANNOTATOR` in `workflows/sdrf_agentic_annotator.nf`, and one `PIPELINE_INITIALISATION` run both modes; `--refine` selects the start and the end. Task names change, so `-resume` runs the agents again once ([#17](https://github.com/bigbio/sdrf-agentic-annotator/pull/17)).
- `SDRF_COVERAGE`, `SDRF_FETCH_BASELINE`, `SDRF_FREEZE_BASELINE` and `REFINE_VERDICT` are typed processes with record I/O ([#17](https://github.com/bigbio/sdrf-agentic-annotator/pull/17)).
- The runner image is pinned by digest in `conf/base.config` instead of the mutable `:dev` tag in four places. The plain processes take their resources from the `process_single` label, under `resourceLimits` ([#17](https://github.com/bigbio/sdrf-agentic-annotator/pull/17)).

### `Fixed`

- The deterministic checks give the review the SHA-256 of the SDRF content with CRLF and a lone CR folded to LF (`sdrf-tools digest`), which the review skill compares with the manifest's `artifact_sha256`. They gave the digest of the bytes, so an unchanged SDRF with CRLF line endings looked changed.
- The provenance record names the model a revise round ran on as its producer: `--escalate_model` in round 1, `--escalate_2_model` in round 2. It named `--annotate_model` (else `--model`) for every revise, which was wrong when an escalation model was set.
- `bin/sdrf_stamp.py` reads and writes cells as raw TSV fields, so the stamp no longer rewrites quotes in other columns.
- The runner image carries a PRIDE ontology cache with the 21 terms that the cache of sdrf-pipelines lacks, among them the sample types `study sample`, `control sample`, `calibration sample` and `blank`. `parse_sdrf` rejected `characteristics[sample type] = study sample` with `is not found in the given ontology list pride`, so about one in five passing SDRFs failed the stamp step. The annotate prompt names `study sample` as the default sample type and lists the other children of `sample type`. After this is merged and the image is rebuilt, the digest in `conf/base.config` has to be updated.
- The pinned runner image (`conf/base.config`) is the build of `main` that carries that corrected cache (`sha256:a470432c…`), so the stamp step accepts `study sample` and the other 20 terms.
- Agent tasks that waited more than an hour for a free slot failed at once with `Agent RPC invocation capability expired after 3600s while the task waited to start`, because Nextflow creates the credentials of every agent task when it creates the task, not when it starts. With `--max_parallel` below the number of PXDs, the later PXDs of a batch were retried and then lost. `agent.rpc.capabilityTimeout` is now 48 hours in `conf/base.config` ([#12](https://github.com/bigbio/sdrf-agentic-annotator/issues/12)).
- `SDRF_COVERAGE` and `SDRF_PREFILL` stopped the run when the PRIDE or Europe PMC lookup kept failing: the early `exit 0` of their fallback skipped the `eval()` outputs that Nextflow reads from `.command.env`. The fallback now runs to the end of the script.

Audit findings from [#12](https://github.com/bigbio/sdrf-agentic-annotator/issues/12):

- Refine mode crashed when it published `<PXD>.refine_verdict.json`.
- `--max_revise 2` took the round-1 verdict as final and then crashed before writing `summary.tsv`.
- `--revise false`, `--refine false` and `--exit_on_review_fail false` given on the command line
  arrived as the string `'false'` and acted as `true`.
- `--max_parallel` did not limit the agents, which only read the `agent` config scope.
- A review report the pipeline could not parse, such as JSON in a markdown code fence, crashed
  the run; a lower-case `pass` counted as FAIL. A PASS without a confidence escaped `--confidence_gate`.
- Refine mode reviewed and published the agent's copy of the baseline, which the agent could
  change, and gave the agent a link to a samplesheet `ref_sdrf`. The new `SDRF_FREEZE_BASELINE`
  copies the baseline into the work directory: one copy is reviewed and published, the agent gets
  another. Refine mode also passed no evidence manifest to `SDRF_REVISE`, dropped a failed refined
  review when revise was off, and read `refined_verdict` as the final verdict for warnings and
  `--exit_on_review_fail`. `refine_summary.tsv` has a new last column, `final_verdict`, which
  applies `--confidence_gate`.
- `--coverage_min` given on the command line failed every review task while its instruction was
  built (`'0.8' > 0` compares a string with a number), and `--subset_mode false` acted as `true`.
- Revised files were published in `<PXD>/revised/revised/`, and a kept refine baseline as
  `<PXD>/baseline/<PXD>.baseline.sdrf.tsv`. Revise round 2 now goes to `<PXD>/revised_2/`, and refine
  mode publishes the chosen SDRF's evidence manifest, review and coverage report next to it.
- New key-free CI job with nf-test unit tests for samplesheet parsing, the summary and the refine gate.
