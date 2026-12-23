/*
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
SUMMARISE_REVIEWS - one summary.tsv row per PXD with the initial and final verdict
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
The final verdict comes from the latest review: revise round 2, else round 1, else the
initial review. If a revise round wrote its files but its review did not finish (the task failed
and was skipped), the final verdict is NO_REVIEW: the revised SDRF has no verdict, and the initial
FAIL does not stand in for it. A PXD of the samplesheet that never reached its first review (its annotation
failed or was skipped, --skip_undeliverable dropped it, or review-existing mode skipped it) gets a row with
NO_SDRF as both verdicts, so no PXD is missing from summary.tsv. Each verdict is the one the provenance record holds (verdictOf): a PASS
report that sdrf-tools refused is a FAIL, as the provenance check of the stamp step would judge it.
----------------------------------------------------------------------------------------
 */

include { verdictOf ; recordedVerdict ; gateVerdict ; readCoverage ; coverageLabel ; manifestOf ; readUncertainties ; escalationTrigger ; chooseNonRegressing ; isTrue } from '../utils_sdrf_agent'

workflow SUMMARISE_REVIEWS {
    take:
    ch_reviewed // records: pxd, review, coverage (initial review; optional manifest and verdict)
    ch_rev1_view // records: pxd, review, coverage (review after revise round 1; optional manifest and verdict)
    ch_rev2_view // records: pxd, review, coverage (review after revise round 2; optional manifest and verdict)
    ch_revised // records: pxd, dir of every revise round that wrote its files ('revised' or 'revised_2')
    ch_pxds // records: pxd of every PXD of the samplesheet

    main:
    conf_thresh = (params.escalate_below_confidence as String).toDouble()
    check_unc = isTrue(params.escalate_on_uncertainty)
    conf_gate = (params.confidence_gate as String).toDouble()
    cov_min = (params.coverage_min as String).toDouble()

    ch_ran1 = ch_revised.filter { r -> r.dir == 'revised' }.map { r -> tuple(r.pxd, true) }
    ch_ran2 = ch_revised.filter { r -> r.dir == 'revised_2' }.map { r -> tuple(r.pxd, true) }
    // One join per round, so each join sees at most one item per PXD and key
    ch_outcomes = ch_reviewed
        .map { r -> tuple(r.pxd, r) }
        .join(ch_rev1_view.map { r -> tuple(r.pxd, r) }, remainder: true)
        .join(ch_rev2_view.map { r -> tuple(r.pxd, r) }, remainder: true)
        .join(ch_ran1, remainder: true)
        .join(ch_ran2, remainder: true)
        .filter { _pxd, ini, _rev1, _rev2, _ran1, _ran2 -> ini }
        .map { pxd, ini, rev1, rev2, ran1, ran2 ->
            def round2 = (ran2 || rev2) ? true : false
            def round1 = (ran1 || rev1) ? true : false
            def roundsRun = round2 ? 2 : (round1 ? 1 : 0)
            def iniRev = verdictOf(ini)
            def trig = escalationTrigger(ini.review, manifestOf(ini), conf_thresh, check_unc, recordedVerdict(ini))
            def chosen = ini
            def chosenStage = 'initial'
            if (round1) {
                def guarded1 = chooseNonRegressing(ini, rev1, 'revised', 'fallback_initial', cov_min)
                chosen = guarded1.chosen
                chosenStage = guarded1.stage
                if (round2) {
                    if (!chosen || !rev2) {
                        chosen = null
                        chosenStage = 'no_review'
                    }
                    else {
                        def fbStage = (chosenStage == 'revised') ? 'fallback_revised' : chosenStage
                        def guarded2 = chooseNonRegressing(chosen, rev2, 'revised_2', fbStage, cov_min)
                        chosen = guarded2.chosen
                        chosenStage = guarded2.stage
                    }
                }
            }
            def reason = round1 ? (trig.escalate ? trig.reason : 'manual') : 'none'
            if (!chosen) {
                return record(
                    summary_line: [pxd, iniRev.verdict, 'NO_REVIEW', 'true', 'NA', 'NA'].join('\t'),
                    escalation_line: [pxd, iniRev.verdict, iniRev.confidence, trig.uncertainties, 'true', reason, roundsRun, 'no_review', 'NO_REVIEW', 'NA', 'NA', 'NA'].join('\t'),
                )
            }
            def review = verdictOf(chosen)
            def verdict = gateVerdict(review.verdict, review.confidence, conf_gate)
            def covLabel = coverageLabel(readCoverage(chosen.coverage))
            def finUnc = readUncertainties(manifestOf(chosen))
            record(
                summary_line: [pxd, iniRev.verdict, verdict, round1 ? 'true' : 'false', review.confidence, covLabel].join('\t'),
                escalation_line: [pxd, iniRev.verdict, iniRev.confidence, trig.uncertainties, round1 ? 'true' : 'false', reason, roundsRun, chosenStage, verdict, review.confidence, finUnc, covLabel].join('\t'),
            )
        }

    ch_no_sdrf = ch_pxds
        .map { r -> tuple(r.pxd, true) }
        .join(ch_reviewed.map { r -> tuple(r.pxd, true) }, remainder: true)
        .filter { _pxd, _listed, reviewed -> !reviewed }
        .map { pxd, _listed, _reviewed -> [pxd, 'NO_SDRF', 'NO_SDRF', 'false', 'NA', 'NA'].join('\t') }

    ch_summary = ch_outcomes
        .map { r -> r.summary_line }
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

    ch_escalation_summary = ch_outcomes
        .map { r -> r.escalation_line }
        .collectFile(
            name: 'escalation_summary.tsv',
            seed: 'pxd\tinitial_verdict\tinitial_confidence\tinitial_uncertainties\tescalated\ttrigger_reason\trounds_run\tchosen_stage\tfinal_verdict\tfinal_confidence\tfinal_uncertainties\tfinal_coverage',
            newLine: true,
            sort: true,
        )

    emit:
    summary = ch_summary // path: summary.tsv (backward-compatible 6-column summary)
    escalation_summary = ch_escalation_summary // path: escalation_summary.tsv
}
