nextflow.enable.types = true

/*
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
SDRF_FETCH_BASELINE - download the existing SDRF for a PXD
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
A plain (non-agent) process. Refine mode uses it when the samplesheet gives no `ref_sdrf`.
`sdrf-tools curated` lists the SDRFs of the PXD in bigbio/sdrf-annotated-datasets. The
process downloads <PXD>.sdrf.tsv (or the only listed file) verbatim as <pxd>.baseline.sdrf.tsv, and its
provenance record (<stem>.provenance.json next to it), if the dataset has one, as
<pxd>.baseline.provenance.json: the refined SDRF's record continues it. Both come from one commit of the
repository (its HEAD, resolved once), so a push between the two downloads cannot pair an SDRF with the
record of another version. A dataset without a record (404) is not an error: the record then starts anew.
It fails when the PXD has no curated SDRF, or has several and none is <PXD>.sdrf.tsv.
----------------------------------------------------------------------------------------
 */

process SDRF_FETCH_BASELINE {

    tag "${pxd}"

    label 'process_single'

    // Exit 2 is a failed lookup or download (network); any other failure is final.
    errorStrategy task.exitStatus == 2 && task.attempt <= 3 ? 'retry' : 'terminate'

    input:
    pxd: String

    output:
    record(
        pxd: pxd,
        baseline: file("${pxd}.baseline.sdrf.tsv"),
        base_record: file("${pxd}.baseline.provenance.json", optional: true),
    )

    script:
    """
    set -uo pipefail
    acc=\$(echo '${pxd}' | tr '[:lower:]' '[:upper:]')

    sdrf-tools curated "\$acc" > curated.json || exit 2
    jq -r --arg acc "\$acc" '.[\$acc][].file' curated.json > files.txt
    n=\$(wc -l < files.txt)

    if [ "\$n" -eq 0 ]; then
        echo "ERROR: bigbio/sdrf-annotated-datasets has no SDRF for \$acc. Refine mode needs one: set ref_sdrf in the samplesheet or annotate without --refine." >&2
        exit 1
    fi
    sdrf=\$(grep -x "datasets/\$acc/\$acc.sdrf.tsv" files.txt || true)
    if [ -z "\$sdrf" ] && [ "\$n" -eq 1 ]; then
        sdrf=\$(cat files.txt)
    fi
    if [ -z "\$sdrf" ]; then
        echo "ERROR: bigbio/sdrf-annotated-datasets has \$n SDRFs for \$acc and none is \$acc.sdrf.tsv. Set ref_sdrf in the samplesheet to choose one:" >&2
        sed 's/^/  /' files.txt >&2
        exit 1
    fi

    # One commit for the SDRF and its record
    rev=\$(git ls-remote https://github.com/bigbio/sdrf-annotated-datasets HEAD | cut -f1) || exit 2
    echo "\$rev" | grep -qE '^[0-9a-f]{40}\$' || {
        echo "ERROR: cannot resolve the HEAD commit of bigbio/sdrf-annotated-datasets." >&2
        exit 2
    }
    raw="https://raw.githubusercontent.com/bigbio/sdrf-annotated-datasets/\$rev"

    curl -fsSL "\$raw/\$sdrf" -o ${pxd}.baseline.sdrf.tsv || exit 2
    head -1 ${pxd}.baseline.sdrf.tsv | cut -f1 | tr -d '\\r\\357\\273\\277' | grep -qix 'source name' || {
        echo "ERROR: \$sdrf did not download as an SDRF table." >&2
        exit 2
    }

    # The published provenance record, if there is one (a 404 is a dataset without a record)
    code=\$(curl -sSL -o ${pxd}.baseline.provenance.json -w '%{http_code}' "\$raw/\${sdrf%.sdrf.tsv}.provenance.json") || exit 2
    case "\$code" in
        200) ;;
        404) rm -f ${pxd}.baseline.provenance.json ;;
        *) echo "ERROR: downloading the provenance record of \$sdrf returned HTTP \$code." >&2; exit 2 ;;
    esac
    """
}
