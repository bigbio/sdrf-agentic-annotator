/*
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
REVISE_SDRF - one revise round: revise a failed SDRF, then score the revised SDRF again
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
The provenance record of the failed review gets a revise entry (the cells changed from the failed SDRF,
by the model and effort that conf/base.config gives the revise agent of this round, `stage`) and the
entry of the new review. It is joined in here, not passed to SDRF_REVISE, so the agent's inputs
(and the task hashes of -resume) are what they were without it.
----------------------------------------------------------------------------------------
 */

include { SDRF_REVISE } from '../../../modules/local/sdrf_revise'
include { SCORE_SDRF } from '../score_sdrf'
include { SDRF_PROVENANCE } from '../../../modules/local/sdrf_provenance'
include { LF_LINE_ENDINGS } from '../lf_line_endings'
include { DECLARE_V2 } from '../declare_v2'
include { stageModel ; stageEffort } from '../utils_sdrf_agent'

workflow REVISE_SDRF {
    take:
    ch_failed // records: pxd, sdrf, manifest, review, samples, technical, runs, evidence, trigger_reason, checks, patterns (all but the first four optional)
    ch_provenance // records: pxd, provenance (the record of the failed review, or null)
    stage // string: 'revise' (round 1) or 'revise_2' (round 2), the agent stage that revised the SDRF

    main:
    // A revised SDRF with CR line endings gets LF ones before its review, and SDRF 2.0.0 declarations, like the
    // input of the first review
    ch_revised = DECLARE_V2(LF_LINE_ENDINGS(SDRF_REVISE(ch_failed)).sdrf).sdrf
    SCORE_SDRF(ch_revised.join(ch_failed.map { r -> record(pxd: r.pxd, evidence: r.evidence) }, by: 'pxd'))
    ch_record = SDRF_PROVENANCE(
        SCORE_SDRF.out.review.map { r -> record(pxd: r.pxd, sdrf: r.sdrf, manifest: r.manifest, review: r.review) }.join(ch_failed.map { r -> record(pxd: r.pxd, step: 'revise', previous: r.sdrf, baseline: null, producer_model: stageModel(stage), producer_effort: stageEffort(stage), reviewer_model: stageModel('review'), reviewer_effort: stageEffort('review')) }, by: 'pxd').join(ch_provenance, by: 'pxd')
    )

    emit:
    revised = ch_revised // records: SDRF_REVISE output
    review = SCORE_SDRF.out.review.join(ch_record, by: 'pxd') // records: pxd, sdrf, manifest, coverage, review, provenance, verdict
    checks = SCORE_SDRF.out.checks // records: pxd, checks, patterns of the revised SDRF
}
