nextflow.enable.types = true

/*
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
SDRF_COVERAGE - deterministic run coverage of an SDRF against the PRIDE deposit
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
A plain (non-agent) process that runs before each review. `sdrf-tools fetch --no-paper` writes the
deposit's run list to evidence/files.json; it skips Europe PMC, which neither the coverage nor
the checks read, so a Europe PMC outage cannot leave the coverage unmeasured. `sdrf-tools audit-existing --json` compares it with
the SDRF's `comment[data file]` values. <pxd>.coverage.json is the `coverage` block of that
report: deposited_runs, annotated_runs, matched_runs, fraction, missing and invented.
If the deposit cannot be read, the file has `fraction: null` and an `error`.
<pxd>.checks.md holds the reviewer's deterministic checks (bin/sdrf_checks.py: SHA-256,
validate-sdrf for the active templates, sdrf-tools structure/check/score/reconcile,
convert-openms, sdrf-tools rules when the image has it, and whether the evidence manifest admits an inferred
channel-to-sample map), so the review agent does not spend turns of its model on them.
With --pattern_cards, a finding that an sdrf-skills pattern card explains names the card, and
<pxd>.patterns.md holds the cards that apply to this SDRF (bin/sdrf_patterns.py), for the revise agent.
With --qc_index the checks end with the SDRF values the raw files contradict (bin/sdrf_qc.py); with --qc_public,
with advisory notes where the label, plex or acquisition method disagrees with the public PRIDE QC export
(bin/sdrf_qc_design.py), which never fail the review on their own.
----------------------------------------------------------------------------------------
 */

process SDRF_COVERAGE {

    tag "${pxd}"

    label 'process_single'

    // Exit 2 is a failed PRIDE lookup. Each retry waits 1, 2 then 3 minutes; after three retries the task writes an `error` instead. The wait is in the
    // directive, not the script, so the task hash (and -resume of running campaigns) is unchanged.
    errorStrategy {
        if (task.exitStatus == 2) {
            sleep(60000L * task.attempt)
            return 'retry'
        }
        // any other failure skips this dataset (stops the run with --fail_fast)
        return params.fail_fast in [true, 'true'] ? 'terminate' : 'ignore'
    }
    maxRetries 3

    input:
    record(
        pxd: String,
        sdrf: Path,
        manifest: Path?,
        qc: Set<Path>,
        qc_public: Path?
    )

    stage:
    // prideQC annotations.tsv files of the dataset (--qc_index); empty when it has none
    stageAs qc, 'qc/*/annotations.tsv'
    // the dataset's folder of the public PRIDE QC export (--qc_public): project.json and one mzQC per run
    stageAs qc_public, 'qc_public/*'

    output:
    record(
        pxd: pxd,
        coverage: file("${pxd}.coverage.json"),
        checks: file("${pxd}.checks.md"),
        patterns: file("${pxd}.patterns.md"),
    )

    topic:
    tuple(task.process, 'sdrf-skills-tools', eval('python -c "import importlib.metadata as m; print(m.version(\'sdrf-skills-tools\'))"')) >> 'versions'
    tuple(task.process, 'sdrf-pipelines', eval('python -c "import importlib.metadata as m; print(m.version(\'sdrf-pipelines\'))"')) >> 'versions'
    tuple(task.process, 'container', task.container) >> 'versions'

    script:
    // No early `exit 0`: the topic eval()s above are appended to the end of this script.
    // Advisory notes from the public PRIDE QC export (--qc_public); nothing is added without it
    def qc_design = qc_public ? "\n    printf '\\n' >> ${pxd}.checks.md; sdrf_qc_design.py compare ${qc_public} ${sdrf} >> ${pxd}.checks.md" : ''
    // the channel map source section reads the producer's evidence manifest (bin/sdrf_channel_source.py)
    def mf = manifest ? "--manifest ${manifest}" : ''
    def cards = params.pattern_cards.toString().trim().toLowerCase() == 'true' ? '--cards "\$SDRF_SKILLS_ROOT/skills/sdrf-annotate/references/patterns"' : ''
    """
    if sdrf-tools fetch ${pxd} --no-paper --out evidence > fetch.log 2>&1; then
        # checks v2 (absolute paths). runs inside a zip of the deposit count as deposited runs (bin/archive_runs.py)
        archive_runs.py evidence/files.json > archive.log 2>&1 || true
        # Exit 1 only means the audit has blockers; the coverage block is still complete.
        sdrf-tools audit-existing ${sdrf} --runs evidence/files.json --json > audit.json || [ \$? -eq 1 ]
        jq '.coverage // {fraction: null, error: ([.findings[] | select(.code | IN("empty", "no_data_file_column")) | .summary] | join("; "))}' \\
            audit.json > ${pxd}.coverage.json
        sdrf_checks.py ${sdrf} ${pxd}.checks.md --record evidence/pride.json --files evidence/files.json ${mf} ${cards} > checks.log 2>&1 || true
        PATTERN_INPUTS="--record evidence/pride.json --files evidence/files.json"
    else
        cat fetch.log >&2
        [ ${task.attempt} -gt 3 ] || exit 2
        jq -n --rawfile log fetch.log '{fraction: null, error: \$log}' > ${pxd}.coverage.json
        sdrf_checks.py ${sdrf} ${pxd}.checks.md ${mf} ${cards} > checks.log 2>&1 || true
        PATTERN_INPUTS=""
    fi
    if [ -n '${cards}' ]; then
        sdrf_patterns.py ${cards} --sdrf ${sdrf} \$PATTERN_INPUTS --out ${pxd}.patterns.md > patterns.log 2>&1 || true
    fi
    [ -s ${pxd}.patterns.md ] || printf '## Patterns that apply to this dataset\n\nNo pattern cards were matched for this run.\n' > ${pxd}.patterns.md
    [ -s ${pxd}.checks.md ] || printf '# Deterministic checks\n\nThe checks could not run. Run them yourself.\n' > ${pxd}.checks.md
    # What the raw files show against what the SDRF says (sdrf_qc.py never fails)
    if [ -d qc ]; then printf '\n' >> ${pxd}.checks.md; sdrf_qc.py compare qc ${sdrf} >> ${pxd}.checks.md; fi${qc_design}
    """
}
