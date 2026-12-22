nextflow.enable.types = true

/*
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
SDRF_LINE_ENDINGS - an SDRF whose rows end in a lone CR, with LF line endings
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
A plain (non-agent) process. The sdrf-tools of bigbio/sdrf-skills folds only CRLF when it reads an SDRF,
so `provenance append --diff-from` fails on an SDRF whose rows end in a lone CR (`new-line character seen
in unquoted field`), and no revise or stamp entry could follow its review. `sdrf_provenance.py line-endings`
writes the SDRF with every CR and CRLF turned into LF, under the same name, before its first review: the
reviewed content, every digest of its provenance record and the published file are then the LF content.
LF_LINE_ENDINGS sends only an SDRF with a lone CR here; any other SDRF keeps its path (and the task hashes
of -resume). An evidence manifest whose artifact_sha256 is the digest of the original bytes (as this image's
sdrf-tools computes it, folding only CRLF) would no longer describe the LF content, and the stamp step's
`provenance check --evidence` would fail: such a manifest is written to lf_manifest/ bound to the LF content
(`manifest_lf`). Any other manifest, or none, gives no `manifest_lf` and is used as it is.
----------------------------------------------------------------------------------------
 */

process SDRF_LINE_ENDINGS {

    tag "${pxd}"

    label 'process_single'

    input:
    record(
        pxd: String,
        sdrf: Path,
        manifest: Path?
    )

    stage:
    stageAs sdrf, 'input/*'
    stageAs manifest, 'input_manifest/*'

    output:
    record(
        pxd: pxd,
        sdrf_lf: file('lf/*'),
        manifest_lf: file('lf_manifest/*', optional: true),
    )

    script:
    // The output has the input's name, in its own folder: never write through the staged link
    """
    mkdir lf lf_manifest
    sdrf_provenance.py line-endings ${sdrf} lf/\$(basename ${sdrf}) ${manifest ? "--manifest ${manifest} --manifest-out lf_manifest/\$(basename ${manifest})" : ''}
    """
}
