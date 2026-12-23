/*
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
REVIEW_REVISE - score an SDRF, then revise and score it again once if the review does not pass
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
A FAIL after the revise round is a content outcome: it stays the final review.
After each review, SDRF_PROVENANCE writes the SDRF's provenance record: the first one starts it with
the input's `origin` (annotate, import or refine), the revise round continues the record of the
first review. The review records carry it as `provenance` (null when no record was written), and
the verdict that it records for the review as `verdict` (empty without a record). The routing, the
regression guard and the summary read a review with that verdict (verdictOf): a PASS report that
sdrf-tools refused is a FAIL in the record, so it gets a revise round like any other FAIL instead of
reaching the stamp step, whose provenance check would fail it.
----------------------------------------------------------------------------------------
 */

include { SCORE_SDRF } from '../score_sdrf'
include { SDRF_PROVENANCE } from '../../../modules/local/sdrf_provenance'
include { REVISE_SDRF } from '../revise_sdrf'
include { refusalOf ; refusedTrigger ; reviseOutcome ; stageModel ; stageEffort ; verdictOf } from '../utils_sdrf_agent'

workflow REVIEW_REVISE {
    take:
    ch_sdrf // records: pxd, sdrf, manifest, validation, samples, technical, runs, evidence, origin, provenance, baseline (validation to evidence, provenance and baseline optional)
    max_rounds // integer: number of revise rounds, 0 or 1

    main:
    SCORE_SDRF(ch_sdrf)
    // The record starts with how the SDRF came about (an existing SDRF can bring its record along)
    ch_provenance = SDRF_PROVENANCE(
        SCORE_SDRF.out.review.map { r -> record(pxd: r.pxd, sdrf: r.sdrf, manifest: r.manifest, review: r.review) }.join(ch_sdrf.map { r -> record(pxd: r.pxd, step: r.origin, provenance: r.provenance, previous: null, baseline: r.baseline, producer_model: stageModel('annotate'), producer_effort: stageEffort('annotate'), reviewer_model: stageModel('review'), reviewer_effort: stageEffort('review')) }, by: 'pxd')
    )
    ch_reviewed = SCORE_SDRF.out.review.join(ch_provenance, by: 'pxd')

    cov_min = (params.coverage_min as String).toDouble()

    // A first review that PASSes is the last review and needs no revise round
    ch_direct_pass = max_rounds >= 1 ? ch_reviewed.filter { r -> verdictOf(r).verdict == 'PASS' } : ch_reviewed
    ch_outcome = ch_direct_pass.map { r -> record(pxd: r.pxd, stage: 'initial', chosen: r, revised: false) }
    ch_review_1 = channel.empty()
    ch_revised = channel.empty()
    ch_last_review = ch_direct_pass
    if (max_rounds >= 1) {
        // Every other first review gets one revise round. A PASS report that sdrf-tools refused is a FAIL here
        // (verdictOf), and the revise agent is told that the report, not the SDRF, was refused.
        ch_not_pass = ch_reviewed.filter { r -> verdictOf(r).verdict != 'PASS' }
        ch_failed_1 = ch_not_pass
            .map { r -> record(pxd: r.pxd, review: r.review, trigger_reason: verdictOf(r).refused ? refusedTrigger(refusalOf(r)) : 'fail') }
            .join(ch_sdrf.map { r -> record(pxd: r.pxd, sdrf: r.sdrf, manifest: r.manifest, samples: r.samples, technical: r.technical, runs: r.runs, evidence: r.evidence) }, by: 'pxd')
            .join(SCORE_SDRF.out.checks, by: 'pxd')
        REVISE_SDRF(ch_failed_1, ch_reviewed.map { r -> record(pxd: r.pxd, provenance: r.provenance) })
        ch_review_1 = REVISE_SDRF.out.review
        ch_revised = REVISE_SDRF.out.revised.map { r -> revisedOutputs(r, 'revised') }

        // Regression guard (reviseOutcome): the revised SDRF replaces the failed one unless its review lost coverage
        ch_guarded = ch_not_pass
            .map { r -> tuple(r.pxd, r) }
            .join(ch_review_1.map { r -> tuple(r.pxd, r) }, remainder: true)
            .join(REVISE_SDRF.out.revised.map { r -> tuple(r.pxd, true) }, remainder: true)
            .filter { _pxd, prev, _rev1, _ran1 -> prev }
            .map { pxd, prev, rev1, ran1 ->
                def o = reviseOutcome(prev, rev1, ran1, cov_min)
                record(pxd: pxd, stage: o.stage, chosen: o.chosen, revised: o.revised, last: o.last)
            }
        ch_outcome = ch_outcome.mix(ch_guarded.map { g -> record(pxd: g.pxd, stage: g.stage, chosen: g.chosen, revised: g.revised) })
        ch_last_review = ch_direct_pass.mix(ch_guarded.filter { g -> g.last != null }.map { g -> g.last })
    }

    ch_revised_review = ch_review_1.map { r -> record(pxd: r.pxd, review: r.review, coverage: r.coverage, provenance: r.provenance, verdict: r.verdict, dir: 'revised') }

    emit:
    reviewed = ch_reviewed // records: pxd, sdrf, manifest, coverage, review, provenance, verdict of the first review
    coverage = SCORE_SDRF.out.coverage // records: pxd, coverage of the first review
    review_1 = ch_review_1 // records: pxd, sdrf, manifest, coverage, review, provenance, verdict after the revise round
    revised = ch_revised // records: SDRF_REVISE output, with its publish dir
    revised_review = ch_revised_review // records: pxd, review, coverage, provenance of the revise round, with its publish dir
    last_review = ch_last_review // records: pxd, sdrf, manifest, coverage, review, provenance, verdict of the last review
    outcome = ch_outcome // records: pxd, stage (initial, revised, fallback_initial or no_review), chosen (the review record of the final verdict, null for no_review), revised (a revise round ran)
}

// The files of one revise round to publish in <pxd>/<dir>/
def revisedOutputs(r, dir) {
    return record(pxd: r.pxd, sdrf: r.sdrf, manifest: r.manifest, validation: r.validation, report: r.report, samples: r.samples, technical: r.technical, runs: r.runs, dir: dir)
}
