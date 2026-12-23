/*
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
IMPORT MODULES AND SUBWORKFLOWS
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
 */

include { SDRF_ANNOTATE } from '../modules/local/sdrf_annotate'
include { SDRF_PREFILL } from '../modules/local/sdrf_prefill'
include { SDRF_STAMP } from '../modules/local/sdrf_stamp'
include { SDRF_DATASETS_TREE } from '../modules/local/sdrf_datasets_tree'
include { SDRF_FETCH_BASELINE } from '../modules/local/sdrf_fetch_baseline'
include { SDRF_FREEZE_BASELINE } from '../modules/local/sdrf_freeze_baseline'
include { SDRF_REFINE } from '../modules/local/sdrf_refine'
include { SDRF_PATTERNS } from '../modules/local/sdrf_patterns'
include { SCORE_SDRF as SCORE_BASELINE } from '../subworkflows/local/score_sdrf'
include { REVIEW_REVISE } from '../subworkflows/local/review_revise'
include { SUMMARISE_REVIEWS } from '../subworkflows/local/summarise_reviews'
include { REFINE_DECISION } from '../subworkflows/local/refine_decision'
include { FINAL_STATUS } from '../subworkflows/local/final_status'
include { LF_LINE_ENDINGS as LF_BASELINE } from '../subworkflows/local/lf_line_endings'
include { LF_LINE_ENDINGS as LF_AGENT } from '../subworkflows/local/lf_line_endings'
include { DECLARE_V2 } from '../subworkflows/local/declare_v2'
include { baseRecordProblem ; datasetsSdrf ; existingSdrf ; isTrue ; publishedRecord ; qcFiles ; readDeliverable ; retireStaleFolder ; retireStaleRecord ; softwareVersionsToYAML ; verdictOf } from '../subworkflows/local/utils_sdrf_agent'

/*
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
RUN MAIN WORKFLOW
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
Annotate mode: annotate each PXD, then review and revise the SDRF.
Refine mode (--refine): refine the existing SDRF of each PXD, review and revise it, and
accept it only if it scores strictly better than the existing SDRF on the same review.
Review-existing mode (--review_existing): review and revise the SDRF already in each row's
`ref_dir` (an earlier annotate task's folder), without annotating again.
----------------------------------------------------------------------------------------
 */

workflow SDRF_AGENTIC_ANNOTATOR {
    take:
    ch_samplesheet // records: pxd, ref_sdrf (refine mode, optional), ref_dir (review-existing mode)

    main:
    ch_escalation_summary = channel.empty()
    ch_annotated = channel.empty()
    ch_reviewed = channel.empty()
    ch_revised = channel.empty()
    ch_revised_review = channel.empty()
    ch_coverage = channel.empty()
    ch_stamp = channel.empty()
    ch_refine_decision = channel.empty()
    ch_refine_verdict = channel.empty()
    // The samplesheet's input paths (ref_sdrf, ref_dir): neither they, a ref_sdrf's published record, nor a folder that
    // holds one is ever retired
    ch_inputs = channel.value(record(paths: []))

    max_rounds = isTrue(params.revise) ? (params.max_revise as Integer) : 0

    if (isTrue(params.refine)) {
        // The existing SDRF is the samplesheet's ref_sdrf, else the one in bigbio/sdrf-annotated-datasets: its commit
        // and listing are looked up once per run (api.github.com), only if a row needs them
        datasets = 'bigbio/sdrf-annotated-datasets'
        ch_inputs = ch_samplesheet.filter { r -> r.ref_sdrf }.map { r -> r.ref_sdrf as String }.toList().map { l -> record(paths: l) }
        ch_to_fetch = ch_samplesheet.filter { r -> !r.ref_sdrf }.map { r -> r.pxd }
        ch_tree = SDRF_DATASETS_TREE(ch_to_fetch.first().map { _pxd -> datasets })
        // The SDRF of each PXD in that listing. A PXD without one (or with several, none named after it) is skipped
        // like one whose published record cannot be continued, so the other PXDs carry on.
        ch_lookup = ch_to_fetch
            .combine(ch_tree)
            .map { pxd, t ->
                def found = datasetsSdrf(pxd, t.sdrfs)
                record(pxd: pxd, commit: t.commit, sdrf: found.sdrf, problem: found.problem)
            }
        ch_fetched = SDRF_FETCH_BASELINE(ch_lookup.filter { r -> !r.problem }.map { r -> record(pxd: r.pxd, repo: datasets, commit: r.commit, sdrf: r.sdrf) })
        // The existing SDRF with its published provenance record (next to ref_sdrf, or fetched with it), or null.
        // Decided before any agent runs: the stamp step's check (--base-record, as in the dataset CI) would fail a
        // refined SDRF whose record cannot continue the published one. Such a PXD is skipped: its refine_summary.tsv
        // row says `skipped` (final_verdict SKIPPED, final_output skipped) and its refine_verdict.json gives the reason.
        ch_candidates = ch_samplesheet
            .filter { r -> r.ref_sdrf }
            .map { r -> record(pxd: r.pxd, baseline: r.ref_sdrf, base_record: publishedRecord(r.ref_sdrf)) }
            .mix(ch_fetched.map { r -> record(pxd: r.pxd, baseline: r.baseline, base_record: r.base_record) })
            .map { r -> r + record(problem: baseRecordProblem(r.baseline, r.base_record)) }
        ch_skipped = ch_candidates
            .filter { r -> r.problem }
            .map { r -> record(pxd: r.pxd, reason: "the existing SDRF ${r.baseline.name} has a published provenance record, but ${r.problem}. A refined SDRF's record must continue the published record. Fix or remove the record next to ref_sdrf (for a dataset of bigbio/sdrf-annotated-datasets, fix it there), or run ${r.pxd} without --refine.") }
            .mix(ch_lookup.filter { r -> r.problem }.map { r -> record(pxd: r.pxd, reason: r.problem) })
            .map { r ->
                log.error("--refine: ${r.pxd} skipped: ${r.reason}")
                r
            }
        ch_existing = ch_candidates.filter { r -> !r.problem }.map { r -> record(pxd: r.pxd, baseline: r.baseline, base_record: r.base_record) }
        // An existing SDRF without a published record starts a new record: one with CR line endings gets LF ones
        // first. One with a record keeps its bytes, as the record's digests are of them.
        ch_lf_baseline = LF_BASELINE(ch_existing.filter { r -> !r.base_record }.map { r -> record(pxd: r.pxd, sdrf: r.baseline, manifest: null) }).sdrf
        // The baseline that is scored and published, a separate copy for the refine agent, and a copy of its published
        // record: the stamp step reads it after a record of an earlier run in --outdir may have been retired below
        ch_frozen = SDRF_FREEZE_BASELINE(
            ch_existing.filter { r -> r.base_record }.map { r -> record(pxd: r.pxd, baseline: r.baseline, base_record: r.base_record) }.mix(ch_lf_baseline.map { r -> record(pxd: r.pxd, baseline: r.sdrf, base_record: null) })
        )
        ch_base_record = ch_frozen.map { r -> record(pxd: r.pxd, base_record: r.base_record) }
        // The sdrf-skills pattern cards that match the baseline and the PRIDE record (--pattern_cards)
        ch_refine_in = isTrue(params.pattern_cards)
            ? ch_frozen.map { r -> record(pxd: r.pxd, baseline: r.agent_baseline) }.join(SDRF_PATTERNS(ch_frozen.map { r -> record(pxd: r.pxd, sdrf: r.baseline) }), by: 'pxd')
            : ch_frozen.map { r -> record(pxd: r.pxd, baseline: r.agent_baseline, patterns: null) }
        ch_sdrf = DECLARE_V2(LF_AGENT(SDRF_REFINE(ch_refine_in)).sdrf).sdrf

        // Refine mode revises the refined SDRF at most once. Its provenance record continues the published
        // record of the existing SDRF (a PXD whose record cannot be continued was skipped above), else starts
        // with an import of the existing SDRF; then the refine agent's annotate entry (the baseline review is not
        // recorded).
        REVIEW_REVISE(
            ch_sdrf.join(ch_frozen.map { r -> record(pxd: r.pxd, baseline: r.baseline) }, by: 'pxd').join(ch_base_record, by: 'pxd').map { r -> r + record(origin: 'refine', provenance: r.base_record) },
            Math.min(max_rounds, 1),
        )

        ch_baseline = ch_sdrf
            .map { r -> record(pxd: r.pxd, manifest: r.baseline_manifest) }
            .join(ch_frozen.map { r -> record(pxd: r.pxd, sdrf: r.baseline) }, by: 'pxd')
        // A kept existing SDRF is published with the frozen copy of its published provenance record, if it has one
        REFINE_DECISION(SCORE_BASELINE(ch_baseline).review.join(ch_base_record, by: 'pxd'), REVIEW_REVISE.out.last_review, ch_skipped, ch_samplesheet.map { r -> record(pxd: r.pxd) })
        ch_summary = REFINE_DECISION.out.summary
        ch_refine_decision = REFINE_DECISION.out.decision
        ch_refine_verdict = REFINE_DECISION.out.verdict
        // An accepted refined SDRF is stamped like an annotated one: this pipeline as its annotation tool and
        // its samples named <PXD>-Sample-<n>. An existing SDRF that was kept is not renamed. Its provenance check
        // compares it with the existing SDRF and its published record, as the dataset CI does for an update.
        ch_stamp = ch_refine_decision
            .filter { d -> d.chosen == 'refined' }
            .map { d -> record(pxd: d.pxd, sdrf: d.sdrf, manifest: d.manifest) }
            .join(REVIEW_REVISE.out.last_review.map { r -> record(pxd: r.pxd, provenance: r.provenance) }, by: 'pxd')
            .join(ch_frozen.map { r -> record(pxd: r.pxd, base_sdrf: r.baseline) }, by: 'pxd')
            .join(ch_base_record, by: 'pxd')
    }
    else if (isTrue(params.review_existing)) {
        // Review an SDRF that is already annotated (the folder of an earlier annotate task, `ref_dir`):
        // no annotate step; the review, revise and stamp steps are those of annotate mode. The provenance record
        // starts with an import entry by the pipeline (a <pxd>.provenance.json in ref_dir is not continued).
        ch_inputs = ch_samplesheet.filter { r -> r.ref_dir }.map { r -> r.ref_dir as String }.toList().map { l -> record(paths: l) }
        ch_existing_sdrf = ch_samplesheet
            .filter { r -> r.ref_dir }
            .map { r -> existingSdrf(r.pxd, r.ref_dir) }
            .filter { m ->
                if (!m.sdrf) {
                    log.warn("--review_existing: ${m.missing} does not exist; ${m.pxd} skipped")
                }
                else if (!m.manifest) {
                    log.warn("--review_existing: ${m.pxd} has no ${m.pxd}.evidence.json in its ref_dir; skipped")
                }
                m.sdrf != null && m.manifest != null
            }
            .map { m -> record(pxd: m.pxd, sdrf: m.sdrf, manifest: m.manifest, validation: m.validation, report: m.report, samples: m.samples, technical: m.technical, runs: m.runs, evidence: m.evidence, origin: 'import', provenance: null, baseline: null) }
        ch_sdrf = LF_AGENT(ch_existing_sdrf).sdrf
        REVIEW_REVISE(ch_sdrf, max_rounds)
        SUMMARISE_REVIEWS(REVIEW_REVISE.out.reviewed, REVIEW_REVISE.out.review_1, REVIEW_REVISE.out.review_2, REVIEW_REVISE.out.revised, ch_samplesheet.map { r -> record(pxd: r.pxd) })
        ch_summary = SUMMARISE_REVIEWS.out.summary
        ch_escalation_summary = SUMMARISE_REVIEWS.out.escalation_summary
        ch_reviewed = REVIEW_REVISE.out.reviewed
        ch_revised = REVIEW_REVISE.out.revised
        ch_revised_review = REVIEW_REVISE.out.revised_review
        ch_coverage = REVIEW_REVISE.out.coverage
        ch_stamp = REVIEW_REVISE.out.last_review.filter { r -> verdictOf(r).verdict == 'PASS' }.map { r -> record(pxd: r.pxd, sdrf: r.sdrf, manifest: r.manifest, provenance: r.provenance, base_sdrf: null, base_record: null) }
    }
    else {
        ch_pxd = ch_samplesheet.map { r -> r.pxd }
        // The evidence sheet uses the ontology caches (--ontology_dir) and the corpus index (default: the bundled one)
        ontology_dir = params.ontology_dir ? file(params.ontology_dir) : null
        corpus_index = file(params.corpus_index ?: "${projectDir}/assets/corpus_index.tsv.gz")
        // --skip_undeliverable: no SDRF of a deposit whose runs cannot be listed could pass the coverage audit
        ch_start = isTrue(params.prefill)
            ? SDRF_PREFILL(ch_pxd.map { pxd -> record(pxd: pxd, ontology_dir: ontology_dir, corpus_index: corpus_index, qc: qcFiles(pxd, params.qc_index)) }).filter { r ->
                def d = readDeliverable(r.deliverable)
                if (isTrue(params.skip_undeliverable) && !d.deliverable) {
                    log.warn("--skip_undeliverable: ${r.pxd} skipped before annotation: ${d.reason}")
                }
                !isTrue(params.skip_undeliverable) || d.deliverable
            }.map { r -> record(pxd: r.pxd, prefill: r.prefill, sheet: isTrue(params.sheet) ? r.sheet : null, prefetched: r.prefetched) }
            : ch_pxd.map { pxd -> record(pxd: pxd, prefill: null, sheet: null, prefetched: null) }
        ch_sdrf = DECLARE_V2(LF_AGENT(SDRF_ANNOTATE(ch_start)).sdrf).sdrf
        REVIEW_REVISE(ch_sdrf.map { r -> r + record(origin: 'annotate', provenance: null, baseline: null) }, max_rounds)
        SUMMARISE_REVIEWS(REVIEW_REVISE.out.reviewed, REVIEW_REVISE.out.review_1, REVIEW_REVISE.out.review_2, REVIEW_REVISE.out.revised, ch_samplesheet.map { r -> record(pxd: r.pxd) })
        ch_summary = SUMMARISE_REVIEWS.out.summary
        ch_escalation_summary = SUMMARISE_REVIEWS.out.escalation_summary
        ch_annotated = ch_sdrf
        ch_reviewed = REVIEW_REVISE.out.reviewed
        ch_revised = REVIEW_REVISE.out.revised
        ch_revised_review = REVIEW_REVISE.out.revised_review
        ch_coverage = REVIEW_REVISE.out.coverage
        // The SDRF of a passing last review, with this pipeline named as its annotation tool
        ch_stamp = REVIEW_REVISE.out.last_review.filter { r -> verdictOf(r).verdict == 'PASS' }.map { r -> record(pxd: r.pxd, sdrf: r.sdrf, manifest: r.manifest, provenance: r.provenance, base_sdrf: null, base_record: null) }
    }

    // The stamped SDRF with its evidence manifest and checked provenance record. A PXD whose stamp task
    // failed (and was skipped) is `failed` in the summary's final_output column.
    ch_final = SDRF_STAMP(ch_stamp)
    FINAL_STATUS(ch_summary, ch_stamp, ch_final)
    ch_summary = FINAL_STATUS.out.summary

    // An earlier run in the same --outdir can have left a provenance record (or a final/ folder) next to files that
    // this run replaces. Where this run publishes files without a record, the old record is deleted (never the
    // published record of a ref_sdrf of this run, which is the user's input): in final/ ...
    ch_final.filter { r -> !r.provenance }.combine(ch_inputs).subscribe { r, inputs -> retireStaleRecord(workflow.outputDir, "${r.pxd}/final/${r.pxd}.provenance.json", inputs.paths) }
    // ... in <pxd>/ (an annotated SDRF, the refine decision's chosen SDRF, or a review), which gets a record only from
    // the first review, or in refine mode from the published record of a kept existing SDRF: otherwise there is none ...
    unrecorded(
        ch_annotated.map { r -> r.pxd }.mix(ch_refine_decision.map { r -> r.pxd }).mix(ch_reviewed.map { r -> r.pxd }),
        ch_reviewed.filter { r -> r.provenance }.map { r -> r.pxd }.mix(ch_refine_decision.filter { r -> r.provenance }.map { r -> r.pxd }),
    ).combine(ch_inputs).subscribe { pxd, inputs -> retireStaleRecord(workflow.outputDir, "${pxd}/${pxd}.provenance.json", inputs.paths) }
    // ... and in revised/ and revised_2/ (a revised SDRF whose review did not run or wrote no record)
    unrecorded(
        ch_revised.map { r -> "${r.pxd}/${r.dir}" }.mix(ch_revised_review.map { r -> "${r.pxd}/${r.dir}" }),
        ch_revised_review.filter { r -> r.provenance }.map { r -> "${r.pxd}/${r.dir}" },
    ).combine(ch_inputs).subscribe { dir, inputs -> retireStaleRecord(workflow.outputDir, "${dir}/${dir.tokenize('/')[0]}.provenance.json", inputs.paths) }
    // A PXD without a final output in this run's summary (failed or none) keeps no final/ folder of an earlier run,
    // unless the folder holds an input of this run. A PXD that refine mode skipped (this run did not look at it) keeps it.
    FINAL_STATUS.out.outcome
        .filter { r -> r.final_output in ['failed', 'none'] }
        .combine(ch_inputs)
        .subscribe { r, inputs -> retireStaleFolder(workflow.outputDir, "${r.pxd}/final", inputs.paths) }

    ch_versions = channel.topic('versions')
        .unique()
        .toList()
        .map { rows -> softwareVersionsToYAML(rows) }
        .collectFile(name: 'software_versions.yml')

    emit:
    summary = ch_summary // path: summary.tsv, or refine_summary.tsv in refine mode
    escalation_summary = ch_escalation_summary // path: escalation_summary.tsv in annotate / review-existing modes
    annotated = ch_annotated
    reviewed = ch_reviewed
    revised = ch_revised
    revised_review = ch_revised_review
    coverage = ch_coverage
    final_sdrf = ch_final // records: pxd, sdrf, validation, names, manifest, provenance, check of each passing SDRF
    refine_decision = ch_refine_decision
    refine_verdict = ch_refine_verdict
    versions = ch_versions // path: software_versions.yml
}

// The keys (a PXD, or <pxd>/<dir>) of `ch_published` that are not in `ch_recorded`, each once, when both are complete:
// folders that this run publishes files in without a provenance record
def unrecorded(ch_published, ch_recorded) {
    return ch_published
        .unique()
        .map { k -> tuple(k, true) }
        .join(ch_recorded.unique().map { k -> tuple(k, true) }, remainder: true)
        .filter { _k, published, recorded -> published && !recorded }
        .map { k, _p, _r -> k }
}
