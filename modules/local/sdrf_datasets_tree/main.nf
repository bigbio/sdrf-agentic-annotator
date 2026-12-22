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
or `-`. SDRF_FETCH_BASELINE downloads from raw.githubusercontent.com at that commit. A failed request is retried
after 30, 60 and 90 seconds, then the run stops. When the task's environment has GITHUB_TOKEN (passed into the
container with docker.envWhitelist, or singularity.envWhitelist / apptainer.envWhitelist), both requests send it in
an Authorization header, so they count against the token's rate limit, not the address's. The task's inputs are
only the repository name, so `-resume` reuses the commit and listing of the first run: run without `-resume` to see
a newer commit of the repository.
----------------------------------------------------------------------------------------
 */

process SDRF_DATASETS_TREE {

    tag "${repo}"

    label 'process_single'

    // Exit 2 is a failed request (network, rate limit); any other failure is final.
    errorStrategy task.exitStatus == 2 && task.attempt <= 3 ? 'retry' : 'terminate'
    maxRetries 3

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
    # A failed request exits 2, which errorStrategy retries: wait first, longer on each attempt (none after the last)
    retry_later() { ${task.attempt <= 3 ? "sleep ${30 * task.attempt}; " : ''}exit 2; }
    api=https://api.github.com/repos/${repo}
    # An optional token (GITHUB_TOKEN in the task's environment) raises the rate limit; it is never printed
    auth=()
    if [ -n "\${GITHUB_TOKEN:-}" ]; then auth=(-H "Authorization: Bearer \$GITHUB_TOKEN"); fi

    rev=\$(curl -fsSL \${auth[@]+"\${auth[@]}"} -H 'Accept: application/vnd.github.sha' "\$api/commits/HEAD") || retry_later
    echo "\$rev" | grep -qE '^[0-9a-f]{40}\$' || {
        echo "ERROR: cannot resolve the HEAD commit of ${repo}." >&2
        retry_later
    }
    curl -fsSL \${auth[@]+"\${auth[@]}"} "\$api/git/trees/\$rev?recursive=1" -o tree.json || retry_later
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
