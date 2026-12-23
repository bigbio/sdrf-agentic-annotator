/*
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
LF_LINE_ENDINGS - give an SDRF with lone CR line endings LF line endings before it is reviewed
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
An SDRF that an agent wrote (annotate, refine, revise), that review-existing mode reads, or the existing SDRF of
refine mode when it has no published provenance record goes through here before its first review. An SDRF
with a lone CR (hasLoneCr) gets LF line endings from SDRF_LINE_ENDINGS; every other record passes as it is,
so its SDRF keeps its path. The records keep all their other fields, except that an evidence manifest
(`manifest`, null if there is none) bound to the original bytes is replaced by a copy bound to the LF content.
----------------------------------------------------------------------------------------
 */

include { SDRF_LINE_ENDINGS } from '../../../modules/local/sdrf_line_endings'
include { hasLoneCr } from '../utils_sdrf_agent'

workflow LF_LINE_ENDINGS {
    take:
    ch_sdrf // records: pxd, sdrf, manifest (or null), any other fields

    main:
    ch_cr = ch_sdrf.filter { r -> hasLoneCr(r.sdrf) }
    ch_lf = SDRF_LINE_ENDINGS(ch_cr.map { r -> record(pxd: r.pxd, sdrf: r.sdrf, manifest: r.manifest) })
    ch_out = ch_sdrf
        .filter { r -> !hasLoneCr(r.sdrf) }
        .mix(ch_cr.join(ch_lf, by: 'pxd').map { r -> r + record(sdrf: r.sdrf_lf, manifest: r.manifest_lf ?: r.manifest) })

    emit:
    sdrf = ch_out // records: the input records, with the SDRF in LF where it had a lone CR
}
