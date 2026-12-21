nextflow.enable.types = true

/*
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
SDRF_FETCH_BASELINE - download the existing SDRF for a PXD
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
A plain (non-agent) process. Refine mode uses it when the samplesheet gives no `ref_sdrf`.
It resolves the HEAD commit of bigbio/sdrf-annotated-datasets once (api.github.com), lists the SDRFs of the
PXD in the tree of that commit, by the rule of `sdrf-tools curated` (every SDRF in datasets/<PXD>/, and a
file stored flat in datasets/ whose name starts with the PXD), and downloads <PXD>.sdrf.tsv (or the only
listed file) verbatim as <pxd>.baseline.sdrf.tsv, and its provenance record (<stem>.provenance.json next to
it), if the dataset has one, as <pxd>.baseline.provenance.json: the refined SDRF's record continues it. The
listing and both downloads come from that one commit, so a push in between cannot pair an SDRF with the
record of another version, or list a file that the commit does not have. A dataset without a record (404) is
not an error: the record then starts anew. It fails when the PXD has no curated SDRF, or has several and
none is <PXD>.sdrf.tsv. Hosts: api.github.com and raw.githubusercontent.com.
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

    api=https://api.github.com/repos/bigbio/sdrf-annotated-datasets

    # One commit for the listing, the SDRF and its record
    rev=\$(curl -fsSL -H 'Accept: application/vnd.github.sha' "\$api/commits/HEAD") || exit 2
    echo "\$rev" | grep -qE '^[0-9a-f]{40}\$' || {
        echo "ERROR: cannot resolve the HEAD commit of bigbio/sdrf-annotated-datasets." >&2
        exit 2
    }
    raw="https://raw.githubusercontent.com/bigbio/sdrf-annotated-datasets/\$rev"

    # The SDRFs of the PXD at that commit, as `sdrf-tools curated` finds them
    curl -fsSL "\$api/git/trees/\$rev?recursive=1" -o tree.json || exit 2
    jq -e '.truncated | not' tree.json > /dev/null || {
        echo "ERROR: GitHub truncated the file listing of bigbio/sdrf-annotated-datasets. Set ref_sdrf in the samplesheet." >&2
        exit 1
    }
    jq -r --arg acc "\$acc" '.tree[].path | select(startswith("datasets/") and endswith(".sdrf.tsv"))
        | (split("/")) as \$p | (if \$p[-2] != "datasets" then \$p[-2] else (\$p[-1] | split(".")[0] | split("-")[0]) end) as \$owner
        | select(\$owner == \$acc)' tree.json > files.txt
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
