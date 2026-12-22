# bigbio/sdrf-agentic-annotator

[![CI](https://github.com/bigbio/sdrf-agentic-annotator/actions/workflows/ci.yml/badge.svg)](https://github.com/bigbio/sdrf-agentic-annotator/actions/workflows/ci.yml)
[![Nextflow](https://img.shields.io/badge/version-%E2%89%A526.10.3-green?style=flat&logo=nextflow&logoColor=white&color=%230DC09D&link=https%3A%2F%2Fnextflow.io)](https://www.nextflow.io/)
[![run with docker](https://img.shields.io/badge/run%20with-docker-0db7ed?labelColor=000000&logo=docker)](https://www.docker.com/)
[![run with singularity](https://img.shields.io/badge/run%20with-singularity-1d355c.svg?labelColor=000000)](https://sylabs.io/docs/)

## Introduction

**bigbio/sdrf-agentic-annotator** annotates PRIDE datasets with [SDRF](https://github.com/bigbio/proteomics-sample-metadata). It runs the [bigbio/sdrf-skills](https://github.com/bigbio/sdrf-skills) workflow in Nextflow `agent` tasks.

```
PXD ──► SDRF_ANNOTATE ──► SDRF_COVERAGE ──► SDRF_REVIEW ──► PASS ──────────────────────────────────────────────────► <outdir>/<PXD>/
                                                       └──► FAIL ──► SDRF_REVISE ──► SDRF_COVERAGE ──► SDRF_REVIEW ──► <outdir>/<PXD>/revised/
```

1. `SDRF_ANNOTATE` creates and validates the SDRF and an evidence manifest. It uses the skill `sdrf-annotate`.
2. `SDRF_COVERAGE` checks every data file in the SDRF against the PRIDE deposit and measures how much of the deposit the SDRF covers.
3. `SDRF_REVIEW` reviews the SDRF in a fresh context, with the coverage report. It uses the skill `sdrf-adversarial-review`.
4. If the review fails, `SDRF_REVISE` fixes the findings, and `SDRF_REVIEW` reviews the revised SDRF again. This happens once by default and up to twice with `--max_revise 2`. Use `--revise false` to skip this step.
5. `summary.tsv` lists the initial and final verdict, confidence and coverage of each PXD, and whether its passing SDRF was stamped into `final/` (`final_output`).

> [!WARNING]
> Nextflow agents are a preview feature. The syntax and behavior can change in future Nextflow releases.

## Usage

This pipeline runs its LLM agents inside a container image, so you must pick a container
profile: `docker` for a local machine or CI, or `singularity`/`apptainer` on an HPC cluster
without root (see [docs/usage.md](docs/usage.md) for the differences).

1. Make a samplesheet with one PXD accession per row:

   ```csv
   pxd
   PXD074155
   ```

2. Store the API key of your LLM provider as the Nextflow secret `LLM_KEY`:

   ```bash
   nextflow secrets set LLM_KEY <your-api-key>
   ```

   One single key is enough: the pipeline delivers it to whichever provider `--api_provider`
   selects. See [docs/usage.md](docs/usage.md) for which key value a provider expects
   (a Google/OpenAI/Anthropic key for built-in providers, or your org's gateway token for an
   OpenAI-compatible gateway such as the EBI AI Gateway).

3. Run the pipeline:

   ```bash
   nextflow run bigbio/sdrf-agentic-annotator -profile docker --input samplesheet.csv --outdir <OUTDIR>
   ```

   On an HPC node, use `-profile singularity` (or `-profile apptainer`) instead of `docker`.

To test the pipeline with one PXD, use `-profile test,docker`.

### Refine mode

`--refine` refines an SDRF that already exists in
[bigbio/sdrf-annotated-datasets](https://github.com/bigbio/sdrf-annotated-datasets) and only
accepts the refined version if it is strictly better annotated (same independent review, scored
on verdict/confidence + coverage, with coverage not worse). The samplesheet can give a
`ref_sdrf` path per PXD, or the pipeline downloads the existing SDRF and its provenance record
from `sdrf-annotated-datasets`, both at one commit (this needs api.github.com, two requests per
run, and raw.githubusercontent.com). A PXD that has no SDRF there, or whose published provenance record does
not end with its SDRF, is skipped with an error before any agent runs: the refined SDRF's record could not
continue it.

```bash
nextflow run bigbio/sdrf-agentic-annotator -profile docker \
    --input refine.csv --outdir <OUTDIR> --refine
```

The chosen SDRF (refined if accepted, otherwise the existing one) is published per PXD as
`<PXD>.sdrf.tsv`, with its evidence manifest, review and coverage report, and a
`<PXD>.refine_verdict.json` explaining the decision. See [docs/usage.md](docs/usage.md) (§ Refine
mode) and [docs/output.md](docs/output.md).

See [docs/usage.md](docs/usage.md) for all options and [docs/output.md](docs/output.md) for the output files.

## Credits

bigbio/sdrf-agentic-annotator was originally written by Jonas Scheid (as
jonasscheid/nf-agent-sdrf) and is maintained in the bigbio organisation. The annotation and
review logic comes from [bigbio/sdrf-skills](https://github.com/bigbio/sdrf-skills). The skills
in `modules/local/*/skills/` are copies of bigbio/sdrf-skills (`sdrf_annotate` and `sdrf_review`
at commit `5f5966b`), under the MIT licence in the `LICENSE` file next to them.

The pipeline structure follows the [nf-core](https://nf-co.re) guidelines, but it is not an nf-core pipeline.

## Contributions and support

See the [contributing guidelines](docs/CONTRIBUTING.md). Report bugs and ask for features in the [GitHub issues](https://github.com/bigbio/sdrf-agentic-annotator/issues).

## Citations

[CITATIONS.md](CITATIONS.md) lists the tools and resources that the pipeline uses.
