nextflow.enable.types = true

/*
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
SDRF_DATASETS_TREE - one commit of bigbio/sdrf-annotated-datasets and the SDRFs in it
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
A plain (non-agent) process that refine mode runs once per run, before SDRF_FETCH_BASELINE fetches the existing
SDRF of each PXD. It resolves the HEAD commit of the repository and lists its tree at that commit: two requests
to api.github.com, whatever the number of PXDs (an unauthenticated client may make 60 an hour). commit.txt holds
the commit; sdrfs.tsv holds every SDRF under datasets/ with its owner, by the rule of `sdrf-tools curated`: the
folder for datasets/<PXD>/..., and for a file stored flat in datasets/ the part of its name before the first `.`
or `-`. SDRF_FETCH_BASELINE downloads from raw.githubusercontent.com at that commit.
----------------------------------------------------------------------------------------
 */

process SDRF_DATASETS_TREE {

    tag "${repo}"

    label 'process_single'

    // Exit 2 is a failed request (network, rate limit); any other failure is final.
    errorStrategy task.exitStatus == 2 && task.attempt <= 3 ? 'retry' : 'terminate'

    input:
    repo: String

    output:
    record(
        commit: file('commit.txt'),
        sdrfs: file('sdrfs.tsv'),
    )

    script:
    """
    set -uo pipefail
    api=https://api.github.com/repos/${repo}

    rev=\$(curl -fsSL -H 'Accept: application/vnd.github.sha' "\$api/commits/HEAD") || exit 2
    echo "\$rev" | grep -qE '^[0-9a-f]{40}\$' || {
        echo "ERROR: cannot resolve the HEAD commit of ${repo}." >&2
        exit 2
    }
    curl -fsSL "\$api/git/trees/\$rev?recursive=1" -o tree.json || exit 2
    jq -e '.truncated | not' tree.json > /dev/null || {
        echo "ERROR: GitHub truncated the file listing of ${repo}. Set ref_sdrf in the samplesheet." >&2
        exit 1
    }
    jq -r '.tree[].path | select(startswith("datasets/") and endswith(".sdrf.tsv"))
        | (split("/")) as \$p | (if \$p[-2] != "datasets" then \$p[-2] else (\$p[-1] | split(".")[0] | split("-")[0]) end) as \$owner
        | "\\(\$owner)\\t\\(.)"' tree.json > sdrfs.tsv
    echo "\$rev" > commit.txt
    rm -f tree.json
    """
}
