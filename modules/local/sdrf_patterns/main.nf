nextflow.enable.types = true

/*
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
SDRF_PATTERNS - the sdrf-skills pattern cards that apply to an SDRF (refine mode)
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
A plain (non-agent) process that runs before SDRF_REFINE. `sdrf-tools fetch --no-paper` writes the
PRIDE record and the deposit's file list to evidence/; bin/sdrf_patterns.py matches the pattern cards of
the image's sdrf-skills bundle against them and the baseline SDRF, and writes <pxd>.patterns.md for the
refine agent. The record matters most here: a baseline that says label free while the record says TMT or
SILAC still gets the labelling cards. If the record cannot be fetched, the cards are matched on the SDRF
alone. It calls no model and never fails the task.
----------------------------------------------------------------------------------------
 */

process SDRF_PATTERNS {
    tag "${pxd}"

    label 'process_single'

    // Exit 2 is a failed PRIDE lookup. Each retry waits 1, 2 then 3 minutes; after three retries the cards
    // are matched without the record.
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
        sdrf: Path
    )

    output:
    record(
        pxd: pxd,
        patterns: file("${pxd}.patterns.md"),
    )

    topic:
    tuple(task.process, 'container', task.container) >> 'versions'

    script:
    """
    CARDS="\$SDRF_SKILLS_ROOT/skills/sdrf-annotate/references/patterns"
    if sdrf-tools fetch ${pxd} --no-paper --out evidence > fetch.log 2>&1; then
        sdrf_patterns.py --cards "\$CARDS" --sdrf ${sdrf} --record evidence/pride.json --files evidence/files.json --out ${pxd}.patterns.md > patterns.log 2>&1 || true
    else
        [ ${task.attempt} -gt 3 ] || exit 2
        sdrf_patterns.py --cards "\$CARDS" --sdrf ${sdrf} --out ${pxd}.patterns.md > patterns.log 2>&1 || true
    fi
    [ -s ${pxd}.patterns.md ] || printf '## Patterns that apply to this dataset\\n\\nNo pattern cards were matched for this run.\\n' > ${pxd}.patterns.md
    """
}
