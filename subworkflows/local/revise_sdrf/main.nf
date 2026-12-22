/*
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
REVISE_SDRF - one revise round: revise a failed SDRF, then score the revised SDRF again
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
The provenance record of the failed review gets a revise entry (the cells changed from the failed SDRF)
and the entry of the new review. It is joined in here, not passed to SDRF_REVISE, so the agent's inputs
(and the task hashes of -resume) are what they were without it.
----------------------------------------------------------------------------------------
 */

include { SDRF_REVISE } from '../../../modules/local/sdrf_revise'
include { SCORE_SDRF } from '../score_sdrf'
include { SDRF_PROVENANCE } from '../../../modules/local/sdrf_provenance'

workflow REVISE_SDRF {
    take:
    ch_failed // records: pxd, sdrf, manifest, review, samples, technical, evidence, trigger_reason, checks, patterns (all but the first four optional)
    ch_provenance // records: pxd, provenance (the record of the failed review, or null), model (the model SDRF_REVISE runs on in this round)

    main:
    ch_revised = SDRF_REVISE(ch_failed)
    SCORE_SDRF(ch_revised.join(ch_failed.map { r -> record(pxd: r.pxd, evidence: r.evidence) }, by: 'pxd'))
    ch_record = SDRF_PROVENANCE(
        SCORE_SDRF.out.review.map { r -> record(pxd: r.pxd, sdrf: r.sdrf, manifest: r.manifest, review: r.review) }.join(ch_failed.map { r -> record(pxd: r.pxd, step: 'revise', previous: r.sdrf, baseline: null) }, by: 'pxd').join(ch_provenance, by: 'pxd')
    )

    emit:
    revised = ch_revised // records: SDRF_REVISE output
    review = SCORE_SDRF.out.review.join(ch_record, by: 'pxd') // records: pxd, sdrf, manifest, coverage, review, provenance
    checks = SCORE_SDRF.out.checks // records: pxd, checks, patterns of the revised SDRF
}
