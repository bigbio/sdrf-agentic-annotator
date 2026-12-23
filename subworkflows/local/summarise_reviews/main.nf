/*
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
SUMMARISE_REVIEWS - one summary.tsv row per PXD with the initial and final verdict
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
The final verdict is the one of the review that REVIEW_REVISE's regression guard chose (`outcome`): the
initial review, or the review after the revise round. If the revise round wrote its files but its review did
not finish (the task failed and was skipped), the final verdict is NO_REVIEW: the revised SDRF has no verdict,
and the initial FAIL does not stand in for it. A PXD of the samplesheet that never reached its first review
(its annotation failed or was skipped, --skip_undeliverable dropped it, or review-existing mode skipped it) gets
a row with NO_SDRF as both verdicts, so no PXD is missing from summary.tsv. Each verdict is the one the
provenance record holds (verdictOf): a PASS report that sdrf-tools refused is a FAIL, as the provenance check
of the stamp step would judge it.
----------------------------------------------------------------------------------------
 */

include { verdictOf ; gateVerdict ; readCoverage ; coverageLabel } from '../utils_sdrf_agent'

workflow SUMMARISE_REVIEWS {
    take:
    ch_reviewed // records: pxd, review, coverage (initial review; optional verdict)
    ch_outcome // records: pxd, stage, chosen (review record of the final verdict, null without one), revised (REVIEW_REVISE.out.outcome)
    ch_pxds // records: pxd of every PXD of the samplesheet

    main:
    conf_gate = (params.confidence_gate as String).toDouble()

    ch_lines = ch_reviewed
        .map { r -> tuple(r.pxd, r) }
        .join(ch_outcome.map { o -> tuple(o.pxd, o) }, remainder: true)
        .filter { _pxd, ini, _out -> ini }
        .map { pxd, ini, out ->
            def iniRev = verdictOf(ini)
            def revised = out ? out.revised : false
            def chosen = out ? out.chosen : ini
            if (!chosen) {
                return [pxd, iniRev.verdict, 'NO_REVIEW', 'true', 'NA', 'NA'].join('\t')
            }
            def review = verdictOf(chosen)
            def verdict = gateVerdict(review.verdict, review.confidence, conf_gate)
            [pxd, iniRev.verdict, verdict, revised ? 'true' : 'false', review.confidence, coverageLabel(readCoverage(chosen.coverage))].join('\t')
        }

    ch_no_sdrf = ch_pxds
        .map { r -> tuple(r.pxd, true) }
        .join(ch_reviewed.map { r -> tuple(r.pxd, true) }, remainder: true)
        .filter { _pxd, _listed, reviewed -> !reviewed }
        .map { pxd, _listed, _reviewed -> [pxd, 'NO_SDRF', 'NO_SDRF', 'false', 'NA', 'NA'].join('\t') }

    ch_summary = ch_lines
        .mix(ch_no_sdrf)
        .collectFile(
            name: 'summary.tsv',
            seed: 'pxd\tinitial_verdict\tfinal_verdict\trevised\tconfidence\tcoverage',
            newLine: true,
            sort: true,
        )
        .combine(ch_reviewed.count())
        .map { tsv, n ->
            if (n == 0) {
                error('No PXD finished its first review: every annotate or review task failed or was skipped. See .nextflow.log.')
            }
            tsv
        }

    emit:
    summary = ch_summary // path: summary.tsv
}
