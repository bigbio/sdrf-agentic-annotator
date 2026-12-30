# bigbio/sdrf-agentic-annotator: Usage

## Samplesheet input

Give the samplesheet with `--input`. It is a CSV file with one column, `pxd`, and one PRIDE accession per row:

```csv
pxd
PXD074155
PXD058436
```

Each accession must be unique. A dataset hosted at jPOST or MassIVE is given by its PXD accession too; a MassIVE dataset without one is given by its MassIVE accession (`MSV000094829`). The pipeline validates the file against [assets/schema_input.json](../assets/schema_input.json) before it starts.

## Refine mode

Refine mode (`--refine`) takes an SDRF that already exists in
[bigbio/sdrf-annotated-datasets](https://github.com/bigbio/sdrf-annotated-datasets) and tries to
produce a better-annotated version — but it only accepts the refined SDRF if, scored by the same
independent adversarial review as the baseline, it is strictly better. Otherwise it keeps the
original.

The refine samplesheet carries the same `pxd` column plus an optional `ref_sdrf` column (an
absolute path to the existing SDRF for that PXD):

```csv
pxd,ref_sdrf
PXD074155,/data/PXD074155.sdrf.tsv
PXD058436,
```

When `ref_sdrf` is empty, `SDRF_DATASETS_TREE` resolves the HEAD commit of
`bigbio/sdrf-annotated-datasets` and lists its SDRFs by the rule of `sdrf-tools curated`, once per
run (two requests to api.github.com, which allows 60 unauthenticated requests an hour per IP address;
a failed request is retried after 30, 60 and 90 seconds, then the run stops). With `-resume`, the run
reuses the commit and listing of the first run; run without `-resume` to refine against a newer commit.
When the task's environment has `GITHUB_TOKEN`, both requests send it in an `Authorization` header and count
against the token's rate limit instead. A container does not see the variable unless it is passed in, for
example with `-c` and a config file that sets `docker.envWhitelist = 'GITHUB_TOKEN'` (or
`singularity.envWhitelist`, `apptainer.envWhitelist`); the token is not written to the task's files.
`SDRF_FETCH_BASELINE` then downloads `<PXD>.sdrf.tsv` at that commit from raw.githubusercontent.com.
If the PXD has only one SDRF with another
name, it takes that file. A PXD without a curated SDRF, or with several and none named
`<PXD>.sdrf.tsv`, is skipped with an error before any agent runs (`chosen` `skipped` in
`refine_summary.tsv`, with the reason in `<PXD>.refine_verdict.json`); the other PXDs carry on.
Set `ref_sdrf` to choose the file in these cases. The provenance record published
with the SDRF (`<stem>.provenance.json` in the same folder) is fetched too, or taken from next to
`ref_sdrf`, so that the refined SDRF's record continues it (see
[output.md](output.md#provenance-record)).

Run it exactly like annotate mode, with `--refine`:

```bash
nextflow run bigbio/sdrf-agentic-annotator -profile docker \
    --input refine.csv --outdir <OUTDIR> --refine \
    --api_provider google --model google/gemini-3.5-flash-lite
```

How refine mode works:

1. **Baseline acquisition** — each row's baseline SDRF comes from `ref_sdrf`, or is fetched from
   `sdrf-annotated-datasets` by PXD.
2. **Refinement** — the `SDRF_REFINE` agent runs the `sdrf-annotate` skill with
   `existing annotation: fix`. The skill audits the baseline and fixes its defects. The agent also
   fills omitted values that a source supports, and validates the result. It also writes a
   baseline evidence manifest that traces the _existing_ SDRF's values to sources (or lists them
   under limitations), so the baseline is scored on the same terms as the refined version.
3. **Same review for both** — the pipeline runs the deterministic `SDRF_COVERAGE` precheck and the
   independent `SDRF_REVIEW` on the baseline and on the refined SDRF. The pipeline copies the
   baseline into the work directory first: the reviewed copy is never touched by the agent, which
   works on a separate copy, and the agents never change a `ref_sdrf` file on disk. Publication
   does when the `ref_sdrf` lies where the run publishes (`<PXD>/` or `<PXD>/final/` under
   `--outdir`): the published SDRF replaces it, and a kept baseline with lone-CR line endings is
   replaced by its LF copy. Keep every `ref_sdrf` out of `--outdir`.
4. **Acceptance gate** — a refined SDRF is accepted only when all of these hold:
   - the refined review verdict is `PASS`,
   - the refined coverage is measurable and not worse than the baseline's, and
   - either the baseline did not `PASS` (FAIL → PASS) or the refined confidence is strictly
     higher.

   Otherwise the existing SDRF is kept. The per-PXD decision is written to
   `<PXD>.refine_verdict.json` and summarised in `refine_summary.tsv` (see
   [docs/output.md](docs/output.md)).

The `--revise` option applies to the refined version: if its first review fails, `SDRF_REVISE`
fixes it and it is re-reviewed once before the gate, as in annotate mode.

## Review-existing mode

Review-existing mode (`--review_existing`) reviews SDRFs that are already annotated, for example
the output of a run that was stopped before its reviews ran, without annotating them again. Each
samplesheet row gives `ref_dir`, the folder of an earlier annotate task:

```csv
pxd,ref_dir
PXD074155,/data/results/run1/PXD074155
```

The folder holds `<PXD>.sdrf.tsv` and `<PXD>.evidence.json` (a row without the manifest is skipped
with a warning), and optionally `<PXD>.validation.txt`, `<PXD>.report.md`, `samples.tsv`,
`technical.tsv` and `evidence/`. The review, revise and stamp steps are those of annotate mode,
so a passing SDRF ends in `final/` as usual. Its provenance record starts with an `import` entry by the
pipeline; a `<PXD>.provenance.json` in the folder is not continued:

```bash
nextflow run bigbio/sdrf-agentic-annotator -profile docker \
    --input existing.csv --outdir <OUTDIR> --review_existing \
    --api_provider google --model google/gemini-3.5-flash-lite
```

## API keys and providers

The agents talk to a language model through Nextflow's `pi` runner, which runs inside the
container image. The API key never lands on disk, in the repository, or in the task
environment: the Nextflow driver passes it to the runner over an RPC channel at run time.

You register exactly one key, the Nextflow secret `LLM_KEY`, and tell the pipeline which
provider it belongs to with `--api_provider`:

```bash
nextflow secrets set LLM_KEY <your-api-key>
```

Nextflow keeps secrets in `~/.nextflow/secrets`, outside the project folder. To keep the key
out of your shell history, put a space before the command.

### What your key actually is depends on the provider type

| Provider type                                                           | `--api_provider`                                           | `LLM_KEY` value                                                    | `models.json` needed?           |
| ----------------------------------------------------------------------- | ---------------------------------------------------------- | ------------------------------------------------------------------ | ------------------------------- |
| Built-in provider (Google, OpenAI, Anthropic, OpenRouter, ...)          | the provider name, e.g. `google`                           | the key that provider issues you (e.g. a Google AI Studio API key) | No — pi ships their config      |
| OpenAI-compatible gateway (your org's gateway, e.g. the EBI AI Gateway) | the gateway name you register in `models.json`, e.g. `ebi` | the bearer/API token the gateway issues you                        | Yes — register the gateway once |

> [!NOTE]
> `--model` is `<provider>/<model>`. The `<provider>` prefix must be the same value you pass
> to `--api_provider` — for a built-in provider it is the built-in provider name, and for a
> gateway it is the provider key from your `models.json`.

### Container profile: docker vs singularity

The agents run in the runner image, so you need a container engine. On a machine with Docker
use `-profile docker`; on an HPC cluster without root use `-profile singularity` (or
`-profile apptainer`). The provider and key setup below is identical whatever profile you use.

### Example A — Google Gemini (built-in provider)

```bash
nextflow secrets set LLM_KEY <google-ai-studio-api-key>
nextflow run bigbio/sdrf-agentic-annotator -profile docker \
    --input samplesheet.csv --outdir <OUTDIR> \
    --api_provider google --model google/gemini-3.5-flash-lite
```

### Example B — EBI AI Gateway (OpenAI-compatible gateway)

Many organisations (including the EBI) front several models behind one OpenAI-compatible
gateway. You register that gateway once in a pi `models.json`, then point the pipeline at it.
Keep the file outside the repository, for example in `runtime/` (git ignores `runtime/`). Do
**not** put the API key in this file — it is delivered from the `LLM_KEY` secret at run time:

```json
{
  "providers": {
    "ebi": {
      "baseUrl": "https://api.ebi.ac.uk/<your-gateway>/v1",
      "api": "openai-completions",
      "models": [{ "id": "openai/DeepSeek-V4-Flash-0731" }]
    }
  }
}
```

- The provider key (`ebi`) is the value you pass to `--api_provider` and to the `<provider>`
  prefix of `--model`.
- The model `id` is the literal string your gateway expects; it is exactly what is sent to the
  base URL, so it must match your gateway's model name.
- `LLM_KEY` is the token your gateway issues you.

```bash
nextflow secrets set LLM_KEY <ebi-gateway-token>
nextflow run bigbio/sdrf-agentic-annotator -profile docker \
    --input samplesheet.csv --outdir <OUTDIR> \
    --models_json $PWD/runtime/models.json \
    --model ebi/openai/DeepSeek-V4-Flash-0731 \
    --api_provider ebi
```

Every profile that can run the agent container bind-mounts `--models_json` read-only at
`/opt/pi-config/models.json` (docker uses `-v`, singularity/apptainer use `-B`). Without
`--models_json`, the image uses [docker/models.json](../docker/models.json), which registers no
providers, so pi uses only its built-in models. For all `models.json` fields, see the [pi model
documentation](https://pi.dev/docs/latest/models).

### Large remote files

The agents read the `Content-Length` of a remote file before they download it. They do not download a file larger than `--max_fetch_bytes`. They read the paper's supplement and the small deposited parameter and design files (such as `mqpar.xml`, `parameters.txt`, `summary.txt`) for every dataset. Of a large result table (`evidence.txt`, `peptides.txt`, an mzTab) they read only the header, and only for a question the other sources leave open. They do not use `msms.txt`. The annotate agent downloads a whole raw file only as a last resort, for a value nothing else settles. If the reviewer can only verify a value from a file above the limit, it reports the value as not fully verifiable.

### Coverage / subset gate

A deterministic `SDRF_COVERAGE` step runs before every review. It runs `sdrf-tools fetch` and
`sdrf-tools audit-existing --json`, which compare each `comment[data file]` in the SDRF with the
deposited runs. `PXDXXX.coverage.json` is the `coverage` block of that report: `deposited_runs`,
`annotated_runs`, `matched_runs`, `fraction`, `missing` and `invented`. The reviewer must fold
this into its verdict:

| Parameter        | Default | Description                                                                                                                                                                                                                            |
| ---------------- | ------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `--coverage_min` | `0.0`   | If an SDRF annotates less than this fraction (0..1) of the deposited runs, the reviewer must treat it as an important finding unless the artifact honestly declares itself a subset. `0.0` = informational only (backward compatible). |
| `--subset_mode`  | `false` | Permit a clearly-declared representative subset (e.g. a huge DIA deposit) to be accepted instead of failing on under-representation.                                                                                                   |

### Confidence gating

Every review records a `confidence` (0..1). A PASS below the following gate, or
without a confidence, is still accepted and passed on, but flagged `LOW_CONF` in
`summary.tsv` so you can revisit it:

| Parameter           | Default | Description                                                                        |
| ------------------- | ------- | ---------------------------------------------------------------------------------- |
| `--confidence_gate` | `0.0`   | Flag PASSes with confidence below this threshold as `LOW_CONF`. `0.0` = no gating. |

### Content FAIL vs infrastructure FAIL

A dataset whose final review is `FAIL` is a _content_ outcome (the SDRF did not
survive review), not an infrastructure error. By default the pipeline publishes the
outputs, logs a warning and completes normally. Only genuine task/infra errors fail
tasks (which auto-retry via `conf/base.config`):

| Parameter               | Default | Description                                                                  |
| ----------------------- | ------- | ---------------------------------------------------------------------------- |
| `--exit_on_review_fail` | `false` | `true` makes the run exit non-zero when any dataset's final verdict is FAIL. |
| `--fail_fast` | `false` | `true` stops the whole run when a task still fails after its retries (an agent task, or a plain step such as the prefill, the coverage check or the SDRF declarations). By default the task is skipped, logged as `Error is ignored`, and the other PXDs carry on; a PXD that was skipped before its first review has the verdicts `NO_SDRF` in `summary.tsv` (chosen `none` in `refine_summary.tsv`), which `--exit_on_review_fail` counts as not passed. If a revise round wrote its files but its re-review was skipped, the row has the final verdict `NO_REVIEW` and `revised` `true`: the revised SDRF has no verdict, and `--exit_on_review_fail` counts it as not passed. If no PXD finishes its first review, the run fails with an error. |

### Evidence sheet

With `--prefill true` (default) and `--sheet true` (default), SDRF_PREFILL also writes `<pxd>.sheet.md`
(`bin/sdrf_sheet.py`, no model): the Methods part of the manuscript, ontology labels found in it with their
sentence, search settings found by pattern, the design read from the run file names, and similar SDRFs from the
annotated corpus (`assets/corpus_index.tsv.gz`, rebuilt with `bin/build_corpus_index.py <corpus checkout> <out>`;
`--corpus_index` uses another). `--ontology_dir` is a folder of ontology label caches (`<name>.parquet` or
`<name>.tsv` with `accession`, `label`, `ontology`); without it the sheet uses the sdrf-pipelines caches of the
runner image (`/opt/cache/sdrf-pipelines/ontologies`). The annotate agent starts from the sheet; the review agent does not see it.

### Raw-file QC evidence

Two optional sources add what the raw files show, per dataset; a dataset with no QC gets nothing and nothing fails.

- `--qc_index`: a folder of `<PXD>.tsv` files, each listing that dataset's prideQC `annotations.tsv` files
  (`bin/sdrf_qc.py`). The sheet gets the instrument, dissociation, collision energy, acquisition method and
  suggested tolerances of the runs; the checks list the SDRF values the raw files contradict.
- `--qc_public`: the root of the public PRIDE QC export, one folder per project with `project.json` and one
  `<run>.mzQC` per run (`bin/sdrf_qc_design.py`). The folder `<root>/<PXD>` is staged when it has a `project.json`.
  The sheet gets a section *Experimental design hints from the raw files (PRIDE QC, exploratory)*: runs with QC and
  failed runs, the inferred acquisition method and MS2 resolution, per TMT/iTRAQ reagent set the reporter-positive
  runs and the channels with and without signal (profile spectra included), precursor mass differences that match
  an isotopic label pair (SILAC, dimethyl, tag vs no tag) apart from the other recurrent shifts, and the runs that
  differ from the majority. The export marks this evidence as exploratory, so the sheet tells the agent to confirm
  it against the paper and never to write a label or channel from it alone. The checks get advisory notes, which
  never fail the review on their own. They judge only the runs of the files the SDRF lists in `comment[data file]`
  (a project can have several SDRFs); when none of them has QC, there is no note, and the checks say so. A
  note is added when the SDRF says label free but most runs carry reporter ions; uses channels without reporter
  signal or more channels than carry signal; has isobaric labels but no run shows reporter ions, and MS2 is high
  resolution in most runs (low-resolution MS2 is usually an MS3/SPS design); states another acquisition method; or
  has no SILAC or dimethyl label while one heavy-label signature is in at least 75% of the runs and in 3 or more.
  SILAC labels without a signature get no note: the shift search misses many real SILAC designs.
  Only the design metrics of each mzQC are kept in memory, one file at a time.

### Pattern cards

With `--pattern_cards true` (default), the agents get the sdrf-skills pattern cards that apply to each dataset:
short worked examples of the patterns most often written wrong (SILAC labels, reagent sites, protein N-terminal
acetylation, fractions, factors, replicates, channel maps), each with correct rows from a reviewed dataset, the
common mistake and why it is wrong. The cards live in the sdrf-skills bundle of the runner image
(`skills/sdrf-annotate/references/patterns`). `bin/sdrf_patterns.py` matches them without a model, on the label,
modifications and columns of the SDRF, the PRIDE record's text and quantification methods, the run file names and
the sheet's search settings, and writes at most 4 cards (6,000 characters):

- annotate: after the evidence sheet (the record, file names and search settings; there is no SDRF yet);
- refine: SDRF_PATTERNS matches the baseline SDRF and the PRIDE record before SDRF_REFINE;
- revise: SDRF_COVERAGE matches the SDRF under review, and a check finding that a card explains ends with
  `(pattern card: <id>)`; the revise agent gets the checks and the cards.

### Models, reasoning effort and cross-family review

Each agent stage can run its own model and thinking effort (`.pi/settings.json` `defaultThinkingLevel`):

- **Annotate / refine**: `--annotate_model` (default: `--model`) and `--annotate_effort`
- **Review**: `--review_model` (default: `--model`) and `--review_effort`
- **Revise**: the annotate model (`--annotate_model`, else `--model`), at the runtime's default effort

With a gateway, list every model you use in the `models.json` provider. Set `--require_cross_family_review` to abort initialisation if `--review_model` belongs to the same model family as `--annotate_model` (preventing same-family self-review blind spots).

| Parameter | Default | Description |
| --- | --- | --- |
| `--require_cross_family_review` | `false` | Error at startup when `--review_model` shares a model family with `--annotate_model`. |

Only a review that does not pass (including a PASS report that `sdrf-tools` refused) enters `SDRF_REVISE`. A regression guard keeps the first review instead of the revised one when the revision lost run coverage (see `--coverage_min`).

### Revise rounds and parallelism

| Parameter        | Default | Description                                                                                                                                                                                                                                                                                                                             |
| ---------------- | ------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `--revise`       | `true`  | Revise an SDRF whose review fails, then review it again. `--revise false` skips this.                                                                                                                                                                                                                                                   |
| `--prefill`      | `true`  | Extract the facts the PRIDE record states (organism, instrument, enzymes, labels, run files) with a non-agent step and give them to the annotate agent. `false` runs the agent without them. |
| `--max_revise`   | `1`     | Number of revise rounds, `0` or `1`. `0` skips the revise step, like `--revise false`.                                                                                                                                                                                                                                                  |
| `--max_parallel` | `0`     | Maximum number of concurrent tasks of each process (each agent, such as `SDRF_ANNOTATE`, and `SDRF_COVERAGE`). `0` keeps the default of 10. The limit is per process, not per run: several agent processes (annotate, review, revise) can each run that many tasks at once, so lower it further to stay within a provider's rate limit. |

### Gemini free tier

The free tier is enough to test one PXD. It is not enough for batches. Limits seen in October 2026:

| Limit                                            | Value   | Effect                                                                                                                                                                                                                          |
| ------------------------------------------------ | ------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Requests per day, `gemini-3.5-flash`             | 20      | One annotation uses more than 20 requests. Use `gemini-3.5-flash-lite`.                                                                                                                                                         |
| Requests per minute, `gemini-3.5-flash`          | 5       | 429 after about 10 tool calls.                                                                                                                                                                                                  |
| Input tokens per minute, `gemini-3.5-flash-lite` | 250,000 | 429 during long agent runs. pi does not retry Gemini 429s, so the task fails and Nextflow starts the agent again from the beginning (see [jonasscheid/nf-agent-sdrf#3](https://github.com/jonasscheid/nf-agent-sdrf/issues/3)). |
| Overloaded models                                | 503     | pi retries without output, up to the retry settings in [conf/base.config](../conf/base.config).                                                                                                                                 |

Quotas are per model, so a different model has its own quota. Keys that start with `AQ.` can fail with `401 ACCESS_TOKEN_TYPE_UNSUPPORTED`. If that happens, create a new key.

## Profiles

Pick exactly one container profile (`docker`, `singularity` or `apptainer`), plus optionally
`test`. The runners are the same in every case; only the container engine differs.

| Profile       | Description                                                                                                                                                 |
| ------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `docker`      | Run the agents in the runner image `ghcr.io/bigbio/sdrf-agentic-annotator` with Docker. Suitable for a local machine or CI.                                 |
| `singularity` | Run the same runner image with Singularity (no root, no daemon). For HPC clusters. Requires Singularity on the execution node.                              |
| `apptainer`   | Same as `singularity`, using Apptainer (the renamed Singularity).                                                                                           |
| `test`        | Annotates one PXD from [assets/samplesheet.csv](../assets/samplesheet.csv). Needs `LLM_KEY`. Combine with a container profile, e.g. `-profile test,docker`. |

## Runner image

[docker/Dockerfile](../docker/Dockerfile) builds the runner image on the pi runner image. It
copies the sdrf-skills bundle and the `parse_sdrf` ontology cache from the published
`ghcr.io/bigbio/sdrf-skills` image (`SDRF_SKILLS_IMAGE`, pinned to a commit tag). It then installs
`sdrf-tools` and `parse_sdrf` at the package versions of that image into a venv on a uv-managed
Python of the same version. The interpreter is not copied, because it needs a newer glibc than
the pi image has.
`SDRF_SKILLS_ROOT` and `CLAUDE_PLUGIN_ROOT` both point to `/opt/sdrf-skills`. GitHub Actions
builds and pushes the image to `ghcr.io/bigbio/sdrf-agentic-annotator`. The pipeline pins the image
by digest in [conf/base.config](../conf/base.config). Update the digest there when the image changes.
To build the image locally:

```bash
docker build -t ghcr.io/bigbio/sdrf-agentic-annotator:dev docker/
```

To use the local build, override the pinned image in a custom config (`-c local.config`):

```groovy
process {
    withLabel: process_single {
        container = 'ghcr.io/bigbio/sdrf-agentic-annotator:dev'
    }
}
agent.container = 'ghcr.io/bigbio/sdrf-agentic-annotator:dev'
```

The image is an OCI/Docker image. Under the `singularity`/`apptainer` profiles, the first use
pulls it from the registry and converts it to a SIF; set `NXF_SINGULARITY_CACHEDIR` (or
`NXF_APPTAINER_CACHEDIR`) to a shared directory so every compute node reuses that pull. If your
cluster cannot reach the registry, build a SIF once with

```bash
singularity build sdrf-agentic-annotator.sif docker://ghcr.io/bigbio/sdrf-agentic-annotator:dev
```

and point the profile at it, or add the cached pull into the shared cache directory.

The pinned image (sdrf-skills `sha-15de674`) has the `sdrf-tools provenance`, `manifest-scope`, `completeness`,
`rules`, `qc` and `conflict-backfill` commands, `provenance check --require-reasons` and the pattern cards. Its provenance records have `schema_version` 2, which an
image built on `sha-91cffce` cannot check (see [output.md](output.md#provenance-record)). An image built on an older bundle without `sdrf-tools provenance`
(such as `sha-2425028`) still runs: the pipeline skips its provenance steps with a warning (see
[output.md](output.md#provenance-record)).

The skills in `modules/local/*/skills/` should have the same commit as the `SDRF_SKILLS_IMAGE` tag
in the Dockerfile, plus the pipeline's own additions to `sdrf-annotate/SKILL.md` (the `label`
default and the study-design paragraph). Both are at sdrf-skills `15de674`, the commit of the Dockerfile's bundle, and the image
pinned in `conf/base.config` is built from it (#81). So `sdrf-tools cellline lookup` answers from the cell-line table
as corrected in bigbio/sdrf-skills#270 (81 rows that contradicted their Cellosaurus entry, such as THP-1 and MV4-11
as megakaryoblastic leukemia) and with the matching fix of bigbio/sdrf-skills#271. The agents' `gather-context.md` in `/opt/sdrf-skills` has §1.6 (the
`conflict` rule ids and shape) and the Preparation row of the source order, and its `schema-check` validates a `conflict`
field and prints the conflict summary the review contract reads. The pipeline does not call `provenance check
--require-reasons` or `conflict-backfill`; its records pass `--require-reasons` because the revise entries carry a reason.
Nextflow cannot load them from bigbio/sdrf-skills yet (see
[jonasscheid/nf-agent-sdrf#1](https://github.com/jonasscheid/nf-agent-sdrf/issues/1)).

Two workflows keep these in step with sdrf-skills:

1. **sdrf-skills sync** (`.github/workflows/sdrf-skills-sync.yml`, daily or by hand with a commit): when
   sdrf-skills main has a published image (`ghcr.io/bigbio/sdrf-skills:sha-<commit>`) newer than the Dockerfile's,
   `.github/scripts/sync_sdrf_skills.py` moves `SDRF_SKILLS_IMAGE` to it and merges each skill folder three ways
   (the skill at the old commit, the copy here, the skill at the new commit), so the pipeline's additions are
   kept, and opens a pull request. A change on both sides in the same place stops the job with the files to merge
   by hand.
2. **Runner image** (`.github/workflows/docker.yml`): after the merged change publishes `:dev`, its `pin` job
   opens a pull request that pins the new digest in `conf/base.config` (`.github/scripts/pin_runner_image.py`).

Pull requests opened with the default `GITHUB_TOKEN` do not start CI. With the repository secret `SDRF_BOT_TOKEN`
(contents and pull-requests write) they do; without it, close and reopen the pull request. Prose that names the
commits, in this file and `docs/output.md`, is still updated by hand.

## Agent requests

The agents follow the bigbio/sdrf-skills workflow without overrides. The pipeline only adds what
the skills cannot know:

- Each request says not to ask questions, so the skills run in unattended mode.
- `SDRF_ANNOTATE` and `SDRF_REVISE` choose `Existing annotation: reannotate`.
- Their requests name `SDRF_REVIEW` as the external reviewer, so they write `<PXD>.validation.txt`
  and do not review their own SDRF.
- The runner has no MCP tools. The agents use `sdrf-tools fetch` and `sdrf-tools ols` instead.
- `SDRF_ANNOTATE`, `SDRF_REFINE` and `SDRF_REVISE` skip the skill's provenance append (Step 9.5 item 2):
  the pipeline writes `<PXD>.provenance.json`. They are told to declare SDRF 2.0.0 (`v2.0.0`, the core
  templates at 2.0.0, other templates at their own version); refine may change these declarations of
  the baseline without a source. `SDRF_DECLARE` raises any 1.x declaration they leave before the review.
- The reviewer receives the original request, the SDRF, the evidence manifest, the validation
  output, `evidence/` and the coverage precheck. It records `confidence` and `coverage`.

## Agent traces

To record the agent conversations, add `-with-agent-trace`. To list the agent runs after a run:

```bash
nextflow lineage find type=AgentRun
```
