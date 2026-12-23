/*
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
REVIEW_REVISE - score an SDRF, then revise and score it again while the review fails
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
Nextflow cannot call a process in a loop, so the rounds are unrolled up to the schema
maximum of 2. A FAIL after the last round is a content outcome: it stays the final review.
After each review, SDRF_PROVENANCE writes the SDRF's provenance record: the first one starts it with
the input's `origin` (annotate, import or refine), each revise round continues the record of the
review before it. The review records carry it as `provenance` (null when no record was written), and
the verdict that it records for the review as `verdict` (empty without a record). The routing, the
regression guard and the summary read a review with that verdict (verdictOf): a PASS report that
sdrf-tools refused is a FAIL in the record, so it gets a revise round like any other FAIL instead of
reaching the stamp step, whose provenance check would fail it.
----------------------------------------------------------------------------------------
 */

include { SCORE_SDRF } from '../score_sdrf'
include { SDRF_PROVENANCE } from '../../../modules/local/sdrf_provenance'
include { REVISE_SDRF as REVISE_ROUND_1 } from '../revise_sdrf'
include { REVISE_SDRF as REVISE_ROUND_2 } from '../revise_sdrf'
include { escalationTrigger ; chooseNonRegressing ; isTrue ; recordedVerdict ; refusalOf ; refusedTrigger ; stageModel ; stageEffort ; verdictOf } from '../utils_sdrf_agent'

workflow REVIEW_REVISE {
    take:
    ch_sdrf // records: pxd, sdrf, manifest, validation, samples, technical, runs, evidence, origin, provenance, baseline (validation to evidence, provenance and baseline optional)
    max_rounds // integer: number of revise rounds, 0 to 2

    main:
    SCORE_SDRF(ch_sdrf)
    // The record starts with how the SDRF came about (an existing SDRF can bring its record along)
    ch_provenance = SDRF_PROVENANCE(
        SCORE_SDRF.out.review.map { r -> record(pxd: r.pxd, sdrf: r.sdrf, manifest: r.manifest, review: r.review) }.join(ch_sdrf.map { r -> record(pxd: r.pxd, step: r.origin, provenance: r.provenance, previous: null, baseline: r.baseline, producer_model: stageModel('annotate'), producer_effort: stageEffort('annotate'), reviewer_model: stageModel('review'), reviewer_effort: stageEffort('review')) }, by: 'pxd')
    )
    ch_reviewed = SCORE_SDRF.out.review.join(ch_provenance, by: 'pxd')
    ch_evidence = ch_sdrf.map { r -> record(pxd: r.pxd, evidence: r.evidence) }

    conf_thresh = (params.escalate_below_confidence as String).toDouble()
    check_unc = isTrue(params.escalate_on_uncertainty)
    cov_min = (params.coverage_min as String).toDouble()

    ch_review_1 = channel.empty()
    ch_review_2 = channel.empty()
    ch_revised = channel.empty()
    ch_last_review = ch_reviewed
    if (max_rounds >= 1) {
        ch_routed_1 = ch_reviewed.map { r ->
            def trig = escalationTrigger(r.review, r.manifest, conf_thresh, check_unc, recordedVerdict(r))
            record(
                pxd: r.pxd,
                sdrf: r.sdrf,
                manifest: r.manifest,
                coverage: r.coverage,
                review: r.review,
                provenance: r.provenance,
                verdict: r.verdict,
                refusal: refusalOf(r),
                escalate: trig.escalate,
                trigger_reason: trig.reason,
            )
        }
        ch_direct_pass = ch_routed_1
            .filter { r -> !r.escalate }
            .map { r -> record(pxd: r.pxd, sdrf: r.sdrf, manifest: r.manifest, coverage: r.coverage, review: r.review, provenance: r.provenance, verdict: r.verdict, refusal: r.refusal) }

        ch_failed_1 = ch_routed_1
            .filter { r -> r.escalate }
            .map { r -> record(pxd: r.pxd, review: r.review, trigger_reason: r.trigger_reason == 'review_refused' ? refusedTrigger(r.refusal) : r.trigger_reason) }
            .join(ch_sdrf.map { r -> record(pxd: r.pxd, sdrf: r.sdrf, manifest: r.manifest, samples: r.samples, technical: r.technical, runs: r.runs, evidence: r.evidence) }, by: 'pxd')
            .join(SCORE_SDRF.out.checks, by: 'pxd')
        REVISE_ROUND_1(ch_failed_1, ch_reviewed.map { r -> record(pxd: r.pxd, provenance: r.provenance) }, 'revise')
        ch_review_1 = REVISE_ROUND_1.out.review
        ch_revised = ch_revised.mix(REVISE_ROUND_1.out.revised.map { r -> revisedOutputs(r, 'revised') })

        // Monotonic regression guard: if Stage 1 was already PASS (escalated due to low_conf or uncertainties)
        // and Round 1 failed review, was skipped, or regressed coverage/confidence/spec, fall back to Stage 1.
        ch_guarded_1_meta = ch_routed_1
            .filter { r -> r.escalate }
            .map { r -> tuple(r.pxd, record(pxd: r.pxd, sdrf: r.sdrf, manifest: r.manifest, coverage: r.coverage, review: r.review, provenance: r.provenance, verdict: r.verdict, refusal: r.refusal)) }
            .join(ch_review_1.map { r -> tuple(r.pxd, r) }, remainder: true)
            .filter { _pxd, prev, _rev1 -> prev }
            .map { _pxd, prev, rev1 -> chooseNonRegressing(prev, rev1, 'revised', 'fallback_initial', cov_min) }
            .filter { g -> g.chosen != null }

        ch_guarded_1 = ch_guarded_1_meta.map { g -> g.chosen }
        ch_last_review = ch_direct_pass.mix(ch_guarded_1)

        if (max_rounds >= 2) {
            ch_r1_base = ch_sdrf
                .map { r -> tuple(r.pxd, r) }
                .join(REVISE_ROUND_1.out.revised.map { r -> tuple(r.pxd, r) }, remainder: true)
                .join(ch_guarded_1_meta.map { g -> tuple(g.chosen.pxd, g.stage) })
                .map { pxd, ini, rev1, st ->
                    def src = (st == 'revised' && rev1 != null) ? rev1 : ini
                    tuple(pxd, record(pxd: pxd, sdrf: src.sdrf, manifest: src.manifest, samples: src.samples, technical: src.technical, runs: src.runs))
                }
            // The checks (and pattern cards) of the SDRF that round 2 revises: the round 1 SDRF, or the initial one on fallback
            ch_checks_2 = SCORE_SDRF.out.checks
                .map { r -> tuple(r.pxd, r) }
                .join(REVISE_ROUND_1.out.checks.map { r -> tuple(r.pxd, r) }, remainder: true)
                .join(ch_guarded_1_meta.map { g -> tuple(g.chosen.pxd, g.stage) })
                .map { _pxd, c0, c1, st -> (st == 'revised' && c1 != null) ? c1 : c0 }
            ch_failed_2 = ch_guarded_1
                .filter { r -> verdictOf(r).verdict != 'PASS' }
                .map { r -> tuple(r.pxd, record(pxd: r.pxd, review: r.review, trigger_reason: verdictOf(r).refused ? refusedTrigger(refusalOf(r)) : 'fail_round_2')) }
                .join(ch_r1_base)
                .map { _pxd, revRec, baseRec ->
                    record(
                        pxd: revRec.pxd,
                        review: revRec.review,
                        trigger_reason: revRec.trigger_reason,
                        sdrf: baseRec.sdrf,
                        manifest: baseRec.manifest,
                        samples: baseRec.samples,
                        technical: baseRec.technical,
                        runs: baseRec.runs,
                    )
                }
                .join(ch_evidence, by: 'pxd')
                .join(ch_checks_2, by: 'pxd')
            // Round 2 revises the SDRF of the stage the guard chose (revised, or initial on fallback): continue that stage's record
            REVISE_ROUND_2(ch_failed_2, ch_guarded_1.map { r -> record(pxd: r.pxd, provenance: r.provenance) }, 'revise_2')
            ch_review_2 = REVISE_ROUND_2.out.review
            ch_revised = ch_revised.mix(REVISE_ROUND_2.out.revised.map { r -> revisedOutputs(r, 'revised_2') })

            ch_guarded_2 = ch_guarded_1_meta
                .filter { g -> verdictOf(g.chosen).verdict != 'PASS' }
                .map { g -> tuple(g.chosen.pxd, g) }
                .join(ch_review_2.map { r -> tuple(r.pxd, r) }, remainder: true)
                .filter { _pxd, g1, _rev2 -> g1 != null }
                .map { _pxd, g1, rev2 ->
                    def fbStage = (g1.stage == 'revised') ? 'fallback_revised' : g1.stage
                    chooseNonRegressing(g1.chosen, rev2, 'revised_2', fbStage, cov_min).chosen
                }
                .filter { chosen -> chosen != null }

            ch_last_review = ch_direct_pass
                .mix(ch_guarded_1.filter { r -> verdictOf(r).verdict == 'PASS' })
                .mix(ch_guarded_2)
        }
    }

    ch_revised_review = ch_review_1
        .map { r -> record(pxd: r.pxd, review: r.review, coverage: r.coverage, provenance: r.provenance, verdict: r.verdict, dir: 'revised') }
        .mix(ch_review_2.map { r -> record(pxd: r.pxd, review: r.review, coverage: r.coverage, provenance: r.provenance, verdict: r.verdict, dir: 'revised_2') })

    emit:
    reviewed = ch_reviewed // records: pxd, sdrf, manifest, coverage, review, provenance, verdict of the first review
    coverage = SCORE_SDRF.out.coverage // records: pxd, coverage of the first review
    review_1 = ch_review_1 // records: pxd, sdrf, manifest, coverage, review, provenance, verdict after revise round 1
    review_2 = ch_review_2 // records: pxd, sdrf, manifest, coverage, review, provenance, verdict after revise round 2
    revised = ch_revised // records: SDRF_REVISE output of each round, with its publish dir
    revised_review = ch_revised_review // records: pxd, review, coverage, provenance of each round, with its publish dir
    last_review = ch_last_review // records: pxd, sdrf, manifest, coverage, review, provenance, verdict of the last review
}

// The files of one revise round to publish in <pxd>/<dir>/
def revisedOutputs(r, dir) {
    return record(pxd: r.pxd, sdrf: r.sdrf, manifest: r.manifest, validation: r.validation, report: r.report, samples: r.samples, technical: r.technical, runs: r.runs, dir: dir)
}
