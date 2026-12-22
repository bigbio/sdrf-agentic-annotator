nextflow.enable.types = true

/*
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
SDRF_FREEZE_BASELINE - copies of the baseline SDRF in the work directory
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
A plain (non-agent) process. <pxd>.baseline.sdrf.tsv is the baseline that refine mode reviews
and, if it is kept, publishes; a samplesheet `ref_sdrf` outside the work directory would not be
published. agent/<pxd>.baseline.sdrf.tsv is a separate copy for the refine agent, so nothing the
agent does to its input changes the baseline it is scored against or the user's file.
<pxd>.baseline.provenance.json is a copy of the published provenance record of the baseline, if it has one:
the stamp step reads it after the run may have retired the record of an earlier run in --outdir (a ref_sdrf
that is <outdir>/<pxd>/<pxd>.sdrf.tsv has its record there), so it must not read the original.
----------------------------------------------------------------------------------------
 */

process SDRF_FREEZE_BASELINE {

    tag "${pxd}"

    label 'process_single'

    input:
    record(
        pxd: String,
        baseline: Path,
        base_record: Path?
    )

    stage:
    stageAs baseline, 'input/*'
    stageAs base_record, 'input_record/*'

    output:
    record(
        pxd: pxd,
        baseline: file("${pxd}.baseline.sdrf.tsv"),
        agent_baseline: file("agent/${pxd}.baseline.sdrf.tsv"),
        base_record: file("${pxd}.baseline.provenance.json", optional: true),
    )

    script:
    """
    cp -L ${baseline} ${pxd}.baseline.sdrf.tsv
    mkdir agent && cp ${pxd}.baseline.sdrf.tsv agent/
    ${base_record ? "cp -L ${base_record} ${pxd}.baseline.provenance.json" : ''}
    """
}
