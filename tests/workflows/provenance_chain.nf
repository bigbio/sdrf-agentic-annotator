/*
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
PROVENANCE_CHAIN - test workflow: the provenance steps of an annotated SDRF, without the agents
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
The annotated SDRF goes through LF_LINE_ENDINGS and DECLARE_V2, its review report (given) gets a provenance
record from SDRF_PROVENANCE, and SDRF_STAMP stamps the SDRF and checks the record, as in annotate mode after a PASS.
Used by tests/workflows/provenance_chain.nf.test only.
----------------------------------------------------------------------------------------
 */

include { LF_LINE_ENDINGS } from '../../subworkflows/local/lf_line_endings'
include { DECLARE_V2 } from '../../subworkflows/local/declare_v2'
include { SDRF_PROVENANCE } from '../../modules/local/sdrf_provenance'
include { SDRF_STAMP } from '../../modules/local/sdrf_stamp'

workflow PROVENANCE_CHAIN {
    take:
    ch_annotated // records: pxd, sdrf, manifest, review (a report of the SDRF after LF_LINE_ENDINGS and DECLARE_V2)

    main:
    ch_sdrf = DECLARE_V2(LF_LINE_ENDINGS(ch_annotated).sdrf).sdrf
    ch_record = SDRF_PROVENANCE(ch_sdrf.map { r -> record(pxd: r.pxd, step: 'annotate', sdrf: r.sdrf, manifest: r.manifest, review: r.review, provenance: null, previous: null, baseline: null, producer_model: 'test/model-a', producer_effort: null, reviewer_model: 'test/model-b', reviewer_effort: null) })
    ch_final = SDRF_STAMP(ch_sdrf.join(ch_record, by: 'pxd').map { r -> record(pxd: r.pxd, sdrf: r.sdrf, manifest: r.manifest, provenance: r.provenance, base_sdrf: null, base_record: null) })

    emit:
    sdrf = ch_sdrf
    record = ch_record
    final_sdrf = ch_final
}
