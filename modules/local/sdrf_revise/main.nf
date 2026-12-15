agent SDRF_REVISE {
    maxIterations 200
    skills 'sdrf-annotate'
    tools 'fs:*', 'shell:bash'

    instruction """\
        Follow the `sdrf-annotate` skill. There are no MCP tools: look terms up with `sdrf-tools ols`.
        The sdrf-skills bundle is at `/opt/sdrf-skills` (the `SDRF_SKILLS_ROOT` environment variable): resolve
        skill paths such as `spec/sdrf-proteomics/TERMS.tsv` or `skills/sdrf-annotate/references/gather-context.md`
        against it. Never search the whole filesystem (`find /`): on a cluster it hangs for tens of minutes.
        To read a PDF, run `pdftotext -layout <file>.pdf <file>.txt`; never write your own parser for a file
        format. Each shell command is stopped after 45 minutes (or 15 minutes of CPU time).
        `evidence/`, if present, holds the record from `sdrf-tools fetch`. You have network access, so
        this is not offline mode.
        The input files are read-only links. Copy `samples.tsv` and `technical.tsv` to `revised/` and fix
        them there; if they are missing, write them from the SDRF first.
        In Step 9, also run `sdrf-tools check` on the SDRF and fix every issue it reports.
        Do not download a deposited file larger than ${params.max_fetch_bytes} bytes. For MaxQuant, read
        mqpar.xml and the small result tables, not msms.txt or raw files.
        """.stripIndent()

    input:
    record(
        pxd: String,
        sdrf: Path,
        manifest: Path,
        review: Path,
        samples: Path?,
        technical: Path?,
        evidence: Path?,
        checks: Path?,
        patterns: Path?
    )

    output:
    record(
        pxd: pxd,
        sdrf: file("revised/${pxd}.sdrf.tsv"),
        manifest: file("revised/${pxd}.evidence.json"),
        validation: file("revised/${pxd}.validation.txt"),
        report: file("revised/${pxd}.revision.md"),
        samples: file("revised/samples.tsv"),
        technical: file("revised/technical.tsv"),
    )

    prompt:
    """
    Revise the SDRF ${sdrf} for ${pxd}. Existing annotation: reannotate.
    The external review ${review} failed. Fix its findings. The evidence manifest is ${manifest}.
    ${checks ? "The deterministic checks of that SDRF are in ${checks}. A finding marked `(pattern card: <id>)` has a worked example at `\$SDRF_SKILLS_ROOT/skills/sdrf-annotate/references/patterns/<id>.md`: read it before you fix that finding." : ''}
    ${patterns && params.pattern_cards ? "${patterns} holds worked examples of the patterns that apply to this dataset; read it before you start. Its rows show structure only: never copy their values." : ''}
    Fix only what the findings name, then validate once. Do not run `sdrf-tools review-gate`, `pending`, `status` or `manifest-coverage`: the pipeline's next review is the gate.
    Every turn is a model request and every file you read is sent again with every later request: combine independent lookups into one shell command per turn, and read a file larger than 40 KB only in the parts you need (grep, sed -n).
    Do not ask questions.
    External reviewer: a separate pipeline task runs `sdrf-adversarial-review` in a fresh context.
    Hand the Step 9.5 review off to it and give the status REVIEW_PENDING_EXTERNAL.
    Before you give the status, list revised/ and write any of these files that is missing; the task fails without every one of them: `revised/${pxd}.sdrf.tsv`; `revised/${pxd}.evidence.json`; `revised/${pxd}.validation.txt` (the full output of `parse_sdrf validate-sdrf` on the revised SDRF); `revised/${pxd}.revision.md` (what changed and why); `revised/samples.tsv`; `revised/technical.tsv`.
    Write the outputs to `revised/` with the default names. Name the report ${pxd}.revision.md: for
    each finding, say what you changed or why you did not.
    """
}
