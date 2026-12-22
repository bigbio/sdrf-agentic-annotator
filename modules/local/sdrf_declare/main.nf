nextflow.enable.types = true

/*
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
SDRF_DECLARE - an SDRF that an agent wrote, with SDRF 2.0.0 declarations
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
A plain (non-agent) process. `sdrf_declare.py` raises a 1.x `comment[sdrf version]` and a core template (base,
sample-metadata, ms-proteomics) declared at 1.x to v2.0.0, keeps the version of every other template, and moves
the lesSDRF `comment[tool metadata]` column to `comment[sdrf annotation tool]`. It runs before the review, so
the reviewer checks the file against what it declares and the agent's provenance entry covers the change: the
stamp cannot do it, as sdrf-tools refuses a stamp entry that changes other columns. An SDRF that needs no change
is copied unchanged. An evidence manifest bound to the agent's bytes is written to declared_manifest/ bound to the
declared content (`manifest_v2`), without the `scope` of a claim on `comment[tool metadata]`; any other manifest, or
none, gives no `manifest_v2` and is used as it is. When the SDRF changed, the agent's validation output gets the
output of `parse_sdrf validate-sdrf` on the declared SDRF appended, in declared_validation/ (`validation_v2`), so
the review and the published folder do not see a validation of other content as the file's own.
----------------------------------------------------------------------------------------
 */

process SDRF_DECLARE {

    tag "${pxd}"

    label 'process_single'

    input:
    record(
        pxd: String,
        sdrf: Path,
        manifest: Path?,
        validation: Path?
    )

    stage:
    stageAs sdrf, 'input/*'
    stageAs manifest, 'input_manifest/*'
    stageAs validation, 'input_validation/*'

    output:
    record(
        pxd: pxd,
        sdrf_v2: file('declared/*'),
        manifest_v2: file('declared_manifest/*', optional: true),
        validation_v2: file('declared_validation/*', optional: true),
    )

    script:
    // The output has the input's name, in its own folder: never write through the staged link
    """
    mkdir declared declared_manifest declared_validation
    sdrf_declare.py ${sdrf} declared/\$(basename ${sdrf}) ${manifest ? "--manifest ${manifest} --manifest-out declared_manifest/\$(basename ${manifest})" : ''} ${validation ? "--validation ${validation} --validation-out declared_validation/\$(basename ${validation})" : ''}
    """
}
