/*
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
FINAL_STATUS - add the outcome of the stamp step to summary.tsv or refine_summary.tsv
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
SDRF_STAMP skips a PXD whose stamped SDRF does not validate, whose stamp changed other columns, or whose
provenance check fails (errorStrategy 'ignore'), so a passing review alone does not mean the PXD has a
final/ folder. The `final_output` column says what it has: `stamped` (final/ holds the stamped SDRF, its
evidence manifest and its checked provenance record), `stamped_unchecked` (the same without a record: the
image's sdrf-tools has no provenance command), `failed` (sent to SDRF_STAMP, but the task failed: no
final/) or `none` (not sent to SDRF_STAMP: the last review did not pass, or refine mode kept the baseline).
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
    ch_out = ch_summary
        .combine(ch_sent)
        .combine(ch_done)
        .map { tsv, sent, done ->
            def lines = tsv.readLines().findAll { line -> line.trim() }
            def at = lines[0].split('\t').toList().indexOf('pxd')
            def body = lines
                .drop(1)
                .collect { line ->
                    def pxd = line.split('\t', -1)[at]
                    "${line}\t${done.status[pxd] ?: (pxd in sent.pxds ? 'failed' : 'none')}"
                }
            [tsv.name, ([lines[0] + '\tfinal_output'] + body).join('\n') + '\n']
        }
        .collectFile { item -> item }

    emit:
    summary = ch_out // path: the summary with a final_output column
}
