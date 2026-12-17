/*
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
REVIEW_REVISE - score an SDRF, then revise and score it again while the review fails
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
Nextflow cannot call a process in a loop, so the rounds are unrolled up to the schema
maximum of 2. A FAIL after the last round is a content outcome: it stays the final review.
----------------------------------------------------------------------------------------
 */

include { SCORE_SDRF } from '../score_sdrf'
include { REVISE_SDRF as REVISE_ROUND_1 } from '../revise_sdrf'
include { REVISE_SDRF as REVISE_ROUND_2 } from '../revise_sdrf'
include { readReview ; escalationTrigger ; chooseNonRegressing ; isTrue } from '../utils_sdrf_agent'

workflow REVIEW_REVISE {
    take:
    ch_sdrf // records: pxd, sdrf, manifest, validation, samples, technical, evidence (all but the first three optional)
    max_rounds // integer: number of revise rounds, 0 to 2

    main:
    SCORE_SDRF(ch_sdrf)
    ch_reviewed = SCORE_SDRF.out.review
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
            def trig = escalationTrigger(r.review, r.manifest, conf_thresh, check_unc)
            record(
                pxd: r.pxd,
                sdrf: r.sdrf,
                manifest: r.manifest,
                coverage: r.coverage,
                review: r.review,
                escalate: trig.escalate,
                trigger_reason: trig.reason,
            )
        }
        ch_direct_pass = ch_routed_1
            .filter { r -> !r.escalate }
            .map { r -> record(pxd: r.pxd, sdrf: r.sdrf, manifest: r.manifest, coverage: r.coverage, review: r.review) }

        ch_failed_1 = ch_routed_1
            .filter { r -> r.escalate }
            .map { r -> record(pxd: r.pxd, review: r.review, trigger_reason: r.trigger_reason) }
            .join(ch_sdrf.map { r -> record(pxd: r.pxd, sdrf: r.sdrf, manifest: r.manifest, samples: r.samples, technical: r.technical, evidence: r.evidence) }, by: 'pxd')
        REVISE_ROUND_1(ch_failed_1)
        ch_review_1 = REVISE_ROUND_1.out.review
        ch_revised = ch_revised.mix(REVISE_ROUND_1.out.revised.map { r -> revisedOutputs(r, 'revised') })

        // Monotonic regression guard: if Stage 1 was already PASS (escalated due to low_conf or uncertainties)
        // and Round 1 failed review, was skipped, or regressed coverage/confidence/spec, fall back to Stage 1.
        ch_guarded_1_meta = ch_routed_1
            .filter { r -> r.escalate }
            .map { r -> tuple(r.pxd, record(pxd: r.pxd, sdrf: r.sdrf, manifest: r.manifest, coverage: r.coverage, review: r.review)) }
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
                    tuple(pxd, record(pxd: pxd, sdrf: src.sdrf, manifest: src.manifest, samples: src.samples, technical: src.technical))
                }
            ch_failed_2 = ch_guarded_1
                .filter { r -> readReview(r.review).verdict != 'PASS' }
                .map { r -> tuple(r.pxd, record(pxd: r.pxd, review: r.review, trigger_reason: 'fail_round_2')) }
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
                    )
                }
                .join(ch_evidence, by: 'pxd')
            REVISE_ROUND_2(ch_failed_2)
            ch_review_2 = REVISE_ROUND_2.out.review
            ch_revised = ch_revised.mix(REVISE_ROUND_2.out.revised.map { r -> revisedOutputs(r, 'revised_2') })

            ch_guarded_2 = ch_guarded_1_meta
                .filter { g -> readReview(g.chosen.review).verdict != 'PASS' }
                .map { g -> tuple(g.chosen.pxd, g) }
                .join(ch_review_2.map { r -> tuple(r.pxd, r) }, remainder: true)
                .filter { _pxd, g1, _rev2 -> g1 != null }
                .map { _pxd, g1, rev2 ->
                    def fbStage = (g1.stage == 'revised') ? 'fallback_revised' : g1.stage
                    chooseNonRegressing(g1.chosen, rev2, 'revised_2', fbStage, cov_min).chosen
                }
                .filter { chosen -> chosen != null }

            ch_last_review = ch_direct_pass
                .mix(ch_guarded_1.filter { r -> readReview(r.review).verdict == 'PASS' })
                .mix(ch_guarded_2)
        }
    }

    ch_revised_review = ch_review_1
        .map { r -> record(pxd: r.pxd, review: r.review, coverage: r.coverage, dir: 'revised') }
        .mix(ch_review_2.map { r -> record(pxd: r.pxd, review: r.review, coverage: r.coverage, dir: 'revised_2') })

    emit:
    reviewed = ch_reviewed // records: pxd, sdrf, manifest, coverage, review of the first review
    coverage = SCORE_SDRF.out.coverage // records: pxd, coverage of the first review
    review_1 = ch_review_1 // records: pxd, sdrf, manifest, coverage, review after revise round 1
    review_2 = ch_review_2 // records: pxd, sdrf, manifest, coverage, review after revise round 2
    revised = ch_revised // records: SDRF_REVISE output of each round, with its publish dir
    revised_review = ch_revised_review // records: pxd, review, coverage of each round, with its publish dir
    last_review = ch_last_review // records: pxd, sdrf, manifest, coverage, review of the last review
}

// The files of one revise round to publish in <pxd>/<dir>/
def revisedOutputs(r, dir) {
    return record(pxd: r.pxd, sdrf: r.sdrf, manifest: r.manifest, validation: r.validation, report: r.report, samples: r.samples, technical: r.technical, dir: dir)
}
