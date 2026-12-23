/*
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
FINAL_STATUS - add the outcome of the stamp step to summary.tsv or refine_summary.tsv
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
SDRF_STAMP skips a PXD whose stamped SDRF does not validate, whose stamp changed other columns, or whose
provenance check fails (errorStrategy 'ignore'), so a passing review alone does not mean the PXD has a
final/ folder. The `final_output` column says what it has: `stamped` (final/ holds the stamped SDRF, its
evidence manifest and its checked provenance record), `stamped_unchecked` (the same without a record: the
image's sdrf-tools has no provenance command), `failed` (sent to SDRF_STAMP, but the task failed: no
final/), `none` (not sent to SDRF_STAMP: the last review did not pass, or refine mode kept the baseline) or
`skipped` (refine mode skipped the PXD before any agent ran: `chosen` is `skipped`, and this run did not look at
the PXD's output). `outcome` gives that value per PXD, so the workflow can retire a final/ folder of an earlier run
that this run's summary says the PXD does not have.
----------------------------------------------------------------------------------------
 */

include { finalOutput } from '../utils_sdrf_agent'

workflow FINAL_STATUS {
    take:
    ch_summary // path: summary.tsv or refine_summary.tsv, with a `pxd` column
    ch_stamp // records: pxd of each SDRF sent to SDRF_STAMP
    ch_final // records: pxd, check (<pxd>.provenance_check.txt) of each SDRF that SDRF_STAMP stamped

    main:
    ch_sent = ch_stamp.map { r -> r.pxd }.toList().map { pxds -> record(pxds: pxds) }
    ch_done = ch_final.map { r -> [r.pxd, finalOutput(r.check)] }.toList().map { pairs -> record(status: pairs.collectEntries()) }
    ch_status = ch_summary
        .combine(ch_sent)
        .combine(ch_done)
        .map { tsv, sent, done ->
            def lines = tsv.readLines().findAll { line -> line.trim() }
            def header = lines[0].split('\t').toList()
            def at = header.indexOf('pxd')
            def chosenAt = header.indexOf('chosen')
            def outcomes = lines
                .drop(1)
                .collect { line ->
                    def cells = line.split('\t', -1)
                    def pxd = cells[at]
                    def skipped = chosenAt >= 0 && cells[chosenAt] == 'skipped'
                    [pxd, done.status[pxd] ?: (pxd in sent.pxds ? 'failed' : (skipped ? 'skipped' : 'none'))]
                }
            def body = [lines.drop(1), outcomes].transpose().collect { line, outcome -> "${line}\t${outcome[1]}" }
            record(name: tsv.name, text: ([lines[0] + '\tfinal_output'] + body).join('\n') + '\n', outcomes: outcomes)
        }
    ch_out = ch_status.map { s -> [s.name, s.text] }.collectFile { item -> item }
    ch_outcome = ch_status.flatMap { s -> s.outcomes.collect { o -> record(pxd: o[0], final_output: o[1]) } }

    emit:
    summary = ch_out // path: the summary with a final_output column
    outcome = ch_outcome // records: pxd, final_output of each PXD in the summary
}
