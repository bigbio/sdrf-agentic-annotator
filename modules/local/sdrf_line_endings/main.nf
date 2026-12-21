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
of -resume).
----------------------------------------------------------------------------------------
 */

process SDRF_LINE_ENDINGS {

    tag "${pxd}"

    label 'process_single'

    input:
    record(
        pxd: String,
        sdrf: Path
    )

    stage:
    stageAs sdrf, 'input/*'

    output:
    record(
        pxd: pxd,
        sdrf_lf: file('lf/*'),
    )

    script:
    // The output has the input's name, in its own folder: never write through the staged link
    """
    mkdir lf
    sdrf_provenance.py line-endings ${sdrf} lf/\$(basename ${sdrf})
    """
}
