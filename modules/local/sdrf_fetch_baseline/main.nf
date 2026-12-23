nextflow.enable.types = true

/*
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
SDRF_FETCH_BASELINE - download the existing SDRF for a PXD
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
A plain (non-agent) process. Refine mode uses it when the samplesheet gives no `ref_sdrf`.
SDRF_DATASETS_TREE gives the workflow, once per run, one commit of `repo` (bigbio/sdrf-annotated-datasets;
`commit`) and the SDRFs of that commit with their owners; the workflow picks the PXD's SDRF in that listing
(`datasetsSdrf`: <PXD>.sdrf.tsv, or the only listed file of the PXD; a PXD without one is skipped, not sent here)
and passes its path as `sdrf`. This process downloads it verbatim as <pxd>.baseline.sdrf.tsv, and its provenance record
(<stem>.provenance.json next to it), if the dataset has one, as <pxd>.baseline.provenance.json: the refined
SDRF's record continues it. The listing and both downloads come from that one commit, so a push in between
cannot pair an SDRF with the record of another version, or list a file that the commit does not have. The
downloads use raw.githubusercontent.com only, so no PXD makes a request to the rate-limited api.github.com.
A dataset without a record (404) is not an error: the record then starts anew.
----------------------------------------------------------------------------------------
 */

process SDRF_FETCH_BASELINE {

    tag "${pxd}"

    label 'process_single'

    // Exit 2 is a failed lookup or download (network), retried; any other failure, or the last retry, skips this
    // dataset (stops the run with --fail_fast).
    errorStrategy task.exitStatus == 2 && task.attempt <= 3 ? 'retry' : ((params.fail_fast as String) == 'true' ? 'terminate' : 'ignore')
    maxRetries 3

    input:
    record(
        pxd: String,
        repo: String,
        commit: Path,
        sdrf: String
    )

    output:
    record(
        pxd: pxd,
        baseline: file("${pxd}.baseline.sdrf.tsv"),
        base_record: file("${pxd}.baseline.provenance.json", optional: true),
    )

    script:
    """
    set -uo pipefail
    # A failed request exits 2, which errorStrategy retries: wait first, longer on each attempt (none after the last)
    retry_later() { ${task.attempt <= 3 ? "sleep ${30 * task.attempt}; " : ''}exit 2; }
    rev=\$(cat ${commit})
    raw="https://raw.githubusercontent.com/${repo}/\$rev"
    sdrf='${sdrf}'

    curl -fsSL "\$raw/\$sdrf" -o ${pxd}.baseline.sdrf.tsv || retry_later
    head -1 ${pxd}.baseline.sdrf.tsv | cut -f1 | tr -d '\\r\\357\\273\\277' | grep -qix 'source name' || {
        echo "ERROR: \$sdrf did not download as an SDRF table." >&2
        retry_later
    }

    # The published provenance record, if there is one (a 404 is a dataset without a record)
    code=\$(curl -sSL -o ${pxd}.baseline.provenance.json -w '%{http_code}' "\$raw/\${sdrf%.sdrf.tsv}.provenance.json") || retry_later
    case "\$code" in
        200) ;;
        404) rm -f ${pxd}.baseline.provenance.json ;;
        *) echo "ERROR: downloading the provenance record of \$sdrf returned HTTP \$code." >&2; retry_later ;;
    esac
    """
}
