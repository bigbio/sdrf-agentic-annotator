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
        The input files are read-only links. Copy `samples.tsv`, `technical.tsv` and `runs.tsv` (if there is one)
        to `revised/` and fix them there; if `samples.tsv` or `technical.tsv` is missing, write it from the SDRF
        first. If there is no `runs.tsv` and the SDRF has a column whose values differ between the runs of one
        source, write `revised/runs.tsv` from the SDRF before you rebuild, so the rebuild keeps those per-file values.
        In Step 9, also run `sdrf-tools check` on the SDRF and fix every real issue it reports. The SDRF is meant for bigbio/sdrf-annotated-datasets: run Step 9's `sdrf-tools rules` too when the image has it (`sdrf-tools rules --help` succeeds) and fix its blockers; otherwise skip it and say so in `<PXD>.validation.txt`.
        If it calls an accession hallucinated or not found, look the accession up yourself (UNIMOD in
        https://www.unimod.org/obo/unimod.obo, other ontologies in OLS): a checker that cannot resolve an
        accession is not evidence that the accession is wrong. Keep an accession that exists and names the
        value, and record the check message and your lookup in the evidence manifest.
        Never delete a correct accession to make the check pass.
        Do not download a deposited file larger than ${params.max_fetch_bytes} bytes. For MaxQuant, read
        mqpar.xml and the small result tables, not msms.txt; of a large result table read only the header.
        `evidence/` is a read-only link too: save anything you download under `revised/downloads/` instead, and
        give its URL as the source `location` in the manifest, so the reviewer can fetch it again.
        """.stripIndent()

    input:
    record(
        pxd: String,
        sdrf: Path,
        manifest: Path,
        review: Path,
        samples: Path?,
        technical: Path?,
        runs: Path?,
        evidence: Path?,
        trigger_reason: String?,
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
        runs: file("revised/runs.tsv", optional: true),
    )

    prompt:
    // review_refused: the report passed the SDRF, but sdrf-tools refused the report itself (the reason follows the colon)
    def isRefusedTrigger = trigger_reason && trigger_reason.startsWith('review_refused')
    def refusal = isRefusedTrigger && trigger_reason.contains(': ') ? trigger_reason.substring(trigger_reason.indexOf(': ') + 2) : 'no reason was recorded'
    def isFailTrigger = !isRefusedTrigger && (!trigger_reason || trigger_reason.contains('fail'))
    """
    Revise the SDRF ${sdrf} for ${pxd}. Existing annotation: reannotate.
    ${isRefusedTrigger
        ? "The review report ${review} passed the SDRF, but sdrf-tools refused the report itself (${refusal}), so the pipeline counts the review as failed. A refused report is usually a fault of the report (an artifact_sha256 that is not the digest of this SDRF, or a report that does not match the review-report schema), which editing the SDRF cannot fix: a new independent review checks what you hand back. Change the SDRF only where a finding in ${review} points to a real problem, keep every verified value intact, and validate once. A finding in the deterministic checks that ${review} does not raise is not a reason to change it. If nothing needs to change, copy ${sdrf} to `revised/${pxd}.sdrf.tsv` unchanged and say so in the revision report."
        : isFailTrigger
            ? "The external review ${review} failed. Fix its findings and resolve any checkable `uncertainties` in ${manifest}, then validate once."
            : "The initial SDRF passed review and was escalated (${trigger_reason}) for targeted verification against ${review} and ${manifest}. Keep verified values intact, resolve `uncertainties` in ${manifest} (or reset unsupported guesses to `not available`, except characteristics[organism part]: see below), and validate once."}
    ${checks ? "The deterministic checks of ${sdrf} are in ${checks}. A finding marked `(pattern card: <id>)` has a worked example at `\$SDRF_SKILLS_ROOT/skills/sdrf-annotate/references/patterns/<id>.md`: read it before you fix that finding." : ''}
    ${patterns && params.pattern_cards.toString().trim().toLowerCase() == 'true' ? "${patterns} holds worked examples of the patterns that apply to this dataset; read it before you start. Its rows show structure only: never copy their values." : ''}
    characteristics[organism part] is the tissue or fluid from the paper, the record or the supplement; for a cell line, its tissue of origin (`sdrf-tools cellline lookup <name>`); never `cell culture`, `cell line`, `primary cell` or the line's name. `multicellular organism` (`whole plant` for a plant) is the part for a whole organism, and `not applicable` only for bacteria, archaea, viruses, single-celled eukaryotes or a synthetic sample. If the paper, the record and the supplement all fail to give the part, never guess a tissue: leave `not available` and add `organism part: needs manual curation` to the manifest's `limitations`; the review then holds the SDRF back.
    Do not run `sdrf-tools review-gate`, `pending`, `status` or `manifest-coverage`: the pipeline's next review is the gate.
    Keep every deposited run from ${sdrf} in the single output `revised/${pxd}.sdrf.tsv`, and verify `revised/${pxd}.evidence.json` with `python3 -m json.tool revised/${pxd}.evidence.json > /dev/null`.
    Every turn is a model request and every file you read is sent again with every later request: combine independent lookups into one shell command per turn, and read a file larger than 40 KB only in the parts you need (grep, sed -n).
    Do not ask questions.
    External reviewer: a separate pipeline task runs `sdrf-adversarial-review` in a fresh context.
    Hand the Step 9.5 review off to it and give the status REVIEW_PENDING_EXTERNAL. Skip Step 9.5 item 2 and do not run `sdrf-tools provenance`: the pipeline writes `${pxd}.provenance.json` itself.
    Declare SDRF 2.0.0: `comment[sdrf version]` `v2.0.0`, and the core templates (base, sample-metadata, ms-proteomics) at the `latest` version in templates.yaml (2.0.0); every other template keeps its released version (`human` v1.1.0). The tool goes into `comment[sdrf annotation tool]`, never `comment[tool metadata]`. After you finish, the pipeline raises a 1.x version or core template to v2.0.0 before the review, so validate against the 2.0.0 templates.
    Before you give the status, list revised/ and write any of these files that is missing; the task fails without every one of them: `revised/${pxd}.sdrf.tsv`; `revised/${pxd}.evidence.json`; `revised/${pxd}.validation.txt` (the full output of `parse_sdrf validate-sdrf` on the revised SDRF); `revised/${pxd}.revision.md` (what changed and why); `revised/samples.tsv`; `revised/technical.tsv`.
    Write the outputs to `revised/` with the default names. Name the report ${pxd}.revision.md: for
    each finding, say what you changed or why you did not.
    """
}
