nextflow.enable.types = true

/*
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
SDRF_STAMP - name this pipeline and the samples of a passing SDRF
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
A plain (non-agent) process. The agents write `manual curation`, which is wrong for an SDRF
that a model produced. bin/sdrf_stamp.py sets `NT=sdrf-agentic-annotator;VV=v<version>`, renames the samples to
`<PXD>-Sample-<n>` (the original names go to <PXD>.sample_names.tsv), and
`parse_sdrf validate-sdrf` (the command that CI of bigbio/sdrf-annotated-datasets runs) has to pass
on the stamped file, so what is published is what was validated. Nothing else in the file changes:
`sdrf_provenance.py stamp-check` compares the tables before and after and fails the task otherwise.
The stamp runs after the review, so the reviewed content (the digest in the evidence manifest and the
review entries) is the content before it. The evidence manifest is published unchanged, and the
provenance record gets a `stamp` entry with the columns and cells the stamp changed;
`sdrf-tools provenance check --require-review --evidence` (the provenance check of that CI) then has to
pass as well, and its output is <PXD>.provenance_check.txt. In refine mode the check gets the published SDRF
and its record (`base_sdrf`, `base_record`) as `--base-sdrf` and `--base-record`, as the CI of a dataset
pull request does, so a record that does not continue the published one fails here too. With an
sdrf-tools that has no `provenance` command, the stamp entry and the check are skipped with a warning,
and the check file says so; an sdrf-tools whose provenance command is there but fails fails the task.
----------------------------------------------------------------------------------------
 */

process SDRF_STAMP {

    tag "${pxd}"

    label 'process_single'

    // A stamped SDRF that does not validate, or whose provenance check fails, is skipped and logged (not
    // published in final/), so one dataset does not stop the others.
    errorStrategy 'ignore'

    input:
    record(
        pxd: String,
        sdrf: Path,
        manifest: Path,
        provenance: Path?,
        base_sdrf: Path?,
        base_record: Path?
    )

    stage:
    // The published SDRF and record of refine mode can have the names of this task's files
    stageAs base_sdrf, 'base/*'
    stageAs base_record, 'base_record/*'

    output:
    record(
        pxd: pxd,
        sdrf: file("${pxd}.sdrf.tsv"),
        validation: file("${pxd}.stamp_validation.txt"),
        names: file("${pxd}.sample_names.tsv"),
        manifest: file("${pxd}.evidence.json"),
        provenance: file("${pxd}.provenance.json", optional: true),
        check: file("${pxd}.provenance_check.txt"),
    )

    topic:
    tuple(task.process, 'sdrf-pipelines', eval('python -c "import importlib.metadata as m; print(m.version(\'sdrf-pipelines\'))"')) >> 'versions'
    tuple(task.process, 'container', task.container) >> 'versions'

    script:
    """
    # The inputs are staged as links that can have the outputs' names: writing <pxd>.sdrf.tsv directly would
    # rewrite the source SDRF through it. Write to a new file, remove the link (not its target), then rename.
    cp -L ${sdrf} reviewed.sdrf.tsv
    sdrf_stamp.py reviewed.sdrf.tsv stamped.sdrf.tsv.tmp ${workflow.manifest.version} ${pxd} ${pxd}.sample_names.tsv
    sdrf_provenance.py stamp-check reviewed.sdrf.tsv stamped.sdrf.tsv.tmp > stamp_changes.json
    rm -f ${pxd}.sdrf.tsv
    mv stamped.sdrf.tsv.tmp ${pxd}.sdrf.tsv
    # A failed copy must stop the task: the staged link would stay under the output's name
    cp -L ${manifest} evidence.json.tmp || { echo "ERROR: ${pxd}: cannot copy the evidence manifest ${manifest}" >&2; exit 1; }
    rm -f ${pxd}.evidence.json && mv evidence.json.tmp ${pxd}.evidence.json
    parse_sdrf validate-sdrf --sdrf_file ${pxd}.sdrf.tsv --use_ols_cache_only > ${pxd}.stamp_validation.txt 2>&1 || { cat ${pxd}.stamp_validation.txt >&2; exit 1; }

    supported=0
    sdrf_provenance.py supported || supported=\$?
    if [ \$supported -eq 0 ]; then
        if ${provenance ? 'true' : 'false'}; then
            # Copy before appending: the staged link has the record's name, and the append would write through it
            cp -L ${provenance} provenance.json.tmp || { echo "ERROR: ${pxd}: cannot copy the provenance record ${provenance}" >&2; exit 1; }
            rm -f ${pxd}.provenance.json && mv provenance.json.tmp ${pxd}.provenance.json
        else
            echo "WARNING: ${pxd}: no provenance record reached the stamp step" >&2
        fi
        [ ! -f ${pxd}.provenance.json ] || sdrf_provenance.py stamp ${pxd} --before reviewed.sdrf.tsv --sdrf ${pxd}.sdrf.tsv --manifest ${pxd}.evidence.json --version '${workflow.manifest.version}' \\
            || echo "WARNING: ${pxd}: the stamp entry could not be appended (see above)" >&2
        sdrf-tools provenance check ${pxd}.sdrf.tsv --record ${pxd}.provenance.json --require-review --evidence ${pxd}.evidence.json \\
            ${base_sdrf ? "--base-sdrf ${base_sdrf}" : ''} ${base_sdrf && base_record ? "--base-record ${base_record}" : ''} \\
            > ${pxd}.provenance_check.txt 2>&1 || { cat ${pxd}.provenance_check.txt >&2; exit 1; }
    elif [ \$supported -ne 3 ]; then
        echo "ERROR: ${pxd}: the provenance command of sdrf-tools fails (see above), so the provenance record cannot be checked" >&2
        exit 1
    else
        # Not the staged record: it describes the content before the stamp
        rm -f ${pxd}.provenance.json
        echo "Skipped: the sdrf-tools of this image has no provenance command (bigbio/sdrf-skills#244), so no provenance record was written or checked." > ${pxd}.provenance_check.txt
        echo "WARNING: ${pxd}: \$(cat ${pxd}.provenance_check.txt)" >&2
    fi
    """
}
