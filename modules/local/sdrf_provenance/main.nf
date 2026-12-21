nextflow.enable.types = true

/*
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
SDRF_PROVENANCE - the provenance record of an SDRF after each review (<pxd>.provenance.json)
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
A plain (non-agent) process that runs after each SDRF_REVIEW. bin/sdrf_provenance.py appends, with
`sdrf-tools provenance append`, the entry of the step that produced the reviewed SDRF (`step`: annotate
or import for a new record; refine, which continues `provenance`, the published record of the existing SDRF,
when it ends with that SDRF; revise to continue `provenance`, the record of the earlier review), then the
review entry from the review report (a report that sdrf-tools refuses is recorded as a FAIL). A revise or
refine that left the SDRF unchanged gets no entry (sdrf-tools refuses it), which the task output says; a
PASS of that content then addresses the open findings of the earlier reviews. The pipeline writes the
record from its own parameters, not the agents: the producer model is `annotate_model` (else `model`), the reviewer model `review_model` (else
`model`), and the version is the pipeline's. An sdrf-tools without the `provenance` command (the runner image pinned before bigbio/sdrf-skills#244)
writes no record: the task logs a warning and succeeds. So does an entry that sdrf-tools refuses, and an
sdrf-tools whose provenance command fails (with an error in the log; SDRF_STAMP then fails on the missing
record); the review flow never waits on a failed record.
----------------------------------------------------------------------------------------
 */

process SDRF_PROVENANCE {

    tag "${pxd}"

    label 'process_single'

    input:
    record(
        pxd: String,
        step: String,
        sdrf: Path,
        manifest: Path,
        review: Path,
        provenance: Path?,
        previous: Path?,
        baseline: Path?
    )

    stage:
    // The earlier record and the SDRF before a revise have the names of this task's files
    stageAs provenance, 'earlier/*'
    stageAs previous, 'previous/*'
    stageAs baseline, 'baseline/*'

    output:
    record(
        pxd: pxd,
        provenance: file("${pxd}.provenance.json", optional: true),
    )

    topic:
    tuple(task.process, 'sdrf-skills-tools', eval('python -c "import importlib.metadata as m; print(m.version(\'sdrf-skills-tools\'))"')) >> 'versions'
    tuple(task.process, 'container', task.container) >> 'versions'

    script:
    def producer = params.annotate_model ?: params.model
    def reviewer = params.review_model ?: params.model
    // No early `exit 0`: the topic eval()s above are appended to the end of this script.
    """
    supported=0
    sdrf_provenance.py supported || supported=\$?
    if [ \$supported -eq 0 ]; then
        sdrf_provenance.py review ${pxd} --step ${step} --sdrf ${sdrf} --manifest ${manifest} --review ${review} \\
            ${provenance ? "--record ${provenance}" : ''} ${previous ? "--previous ${previous}" : ''} ${baseline ? "--baseline ${baseline}" : ''} \\
            --producer-model '${producer}' --reviewer-model '${reviewer}' --version '${workflow.manifest.version}' \\
            || echo "WARNING: ${pxd}: the provenance record could not be written (see above); later steps of ${pxd} record nothing" >&2
    elif [ \$supported -eq 3 ]; then
        echo "WARNING: ${pxd}: the sdrf-tools of this image has no provenance command, so no provenance record is written (bigbio/sdrf-skills#244 is not in the image yet)" >&2
    else
        echo "ERROR: ${pxd}: the provenance command of sdrf-tools fails (see above), so no provenance record is written; the stamp step of ${pxd} will fail" >&2
    fi
    """
}
