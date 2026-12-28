/*
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
SCORE_SDRF - coverage precheck and independent adversarial review of an SDRF
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
 */

include { SDRF_COVERAGE } from '../../../modules/local/sdrf_coverage'
include { SDRF_REVIEW } from '../../../modules/local/sdrf_review'
include { qcFiles ; qcPublicDir } from '../utils_sdrf_agent'

workflow SCORE_SDRF {
    take:
    ch_sdrf // records: pxd, sdrf, manifest, validation (optional), evidence (optional)

    main:
    // With --qc_index, the checks also compare the SDRF with what the raw files show (prideQC); with --qc_public,
    // they add advisory notes from the public PRIDE QC export
    ch_coverage = SDRF_COVERAGE(ch_sdrf.map { r -> record(pxd: r.pxd, sdrf: r.sdrf, manifest: r.manifest, qc: qcFiles(r.pxd, params.qc_index), qc_public: qcPublicDir(r.pxd, params.qc_public)) })

    // The reviewer gets the original request and the hand-off files, never the producer report
    ch_review = SDRF_REVIEW(
        ch_sdrf.map { r -> record(pxd: r.pxd, sdrf: r.sdrf, manifest: r.manifest, validation: r.validation, evidence: r.evidence) }.join(ch_coverage.map { r -> record(pxd: r.pxd, coverage: r.coverage, checks: r.checks) }, by: 'pxd')
    )

    emit:
    review = ch_review // records: pxd, sdrf, manifest, coverage, review
    coverage = ch_coverage.map { r -> record(pxd: r.pxd, coverage: r.coverage) } // records: pxd, coverage
    checks = ch_coverage.map { r -> record(pxd: r.pxd, checks: r.checks, patterns: r.patterns) } // records: pxd, checks, patterns (for revise)
}
