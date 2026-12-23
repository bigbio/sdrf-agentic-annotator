/*
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
DECLARE_V2 - give an SDRF that an agent wrote SDRF 2.0.0 declarations before it is reviewed
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
The SDRF of every annotate, refine and revise task goes through SDRF_DECLARE after LF_LINE_ENDINGS: a 1.x
`comment[sdrf version]` or core template becomes v2.0.0 and `comment[tool metadata]` becomes
`comment[sdrf annotation tool]` (bin/sdrf_declare.py). An existing SDRF (the baseline of refine mode, the SDRF of
review-existing mode) does not: its bytes are what its import entry and the published record describe. The records
keep all their other fields, except that an evidence manifest (`manifest`, null if there is none) bound to the
agent's bytes is replaced by a copy bound to the declared content, and the agent's validation output (`validation`,
null if there is none) of an SDRF that changed by a copy with the validation of the declared SDRF appended.
----------------------------------------------------------------------------------------
 */

include { SDRF_DECLARE } from '../../../modules/local/sdrf_declare'

workflow DECLARE_V2 {
    take:
    ch_sdrf // records: pxd, sdrf, manifest (or null), validation (or null), any other fields

    main:
    ch_declared = SDRF_DECLARE(ch_sdrf.map { r -> record(pxd: r.pxd, sdrf: r.sdrf, manifest: r.manifest, validation: r.validation) })
    ch_out = ch_sdrf.join(ch_declared, by: 'pxd').map { r -> r + record(sdrf: r.sdrf_v2, manifest: r.manifest_v2 ?: r.manifest, validation: r.validation_v2 ?: r.validation) }

    emit:
    sdrf = ch_out // records: the input records, with the SDRF declaring 2.0.0
}
