agent SDRF_REVIEW {
    maxIterations 200
    skills 'sdrf-adversarial-review'
    tools 'fs:*', 'shell:bash'

    instruction """\
        Follow the `sdrf-adversarial-review` skill. There are no MCP tools: use `sdrf-tools fetch` and
        `sdrf-tools ols`.
        The sdrf-skills bundle is at `/opt/sdrf-skills` (the `SDRF_SKILLS_ROOT` environment variable): resolve
        skill paths such as `spec/sdrf-proteomics/TERMS.tsv` or `skills/sdrf-annotate/references/gather-context.md`
        against it. Never search the whole filesystem (`find /`): on a cluster it hangs for tens of minutes.
        To read a PDF, run `pdftotext -layout <file>.pdf <file>.txt`; never write your own parser for a file
        format. Each shell command is stopped after 45 minutes (or 15 minutes of CPU time).
        Use the `missing` and `invented` runs of the coverage precheck in the file_mapping pass.
        ${(params.coverage_min as String).toDouble() > 0 ? "If the precheck `fraction` is below ${params.coverage_min}, report an important finding. Make it a blocker if nothing in the SDRF or manifest declares a subset." : ''}
        ${params.subset_mode.toString().trim().toLowerCase() == 'true' ? 'A clearly declared representative subset can pass: record the disclosure in the summary.' : ''}
        Do not download a deposited file larger than ${params.max_fetch_bytes} bytes. If a value can only
        be checked in a larger file, report it as not fully verifiable.
        """.stripIndent()

    input:
    record(
        pxd: String,
        sdrf: Path,
        manifest: Path,
        coverage: Path,
        validation: Path?,
        evidence: Path?,
        checks: Path?
    )

    output:
    record(
        pxd: pxd,
        sdrf: sdrf,
        manifest: manifest,
        coverage: coverage,
        review: file("${pxd}.review.json"),
    )

    prompt:
    """
    Original request: Annotate ${pxd}. Existing annotation: reannotate.
    Review the SDRF ${sdrf} with the evidence manifest ${manifest}.
    ${validation ? "The producer's validation output is ${validation}." : ''}
    ${evidence ? "The manifest's local evidence files are in ${evidence}/." : ''}
    The deterministic coverage precheck is ${coverage}.
    ${checks ? "The pipeline already hashed the SDRF and ran the deterministic checks of the skill's steps 1 and 3 (validate-sdrf for the active templates, sdrf-tools structure, check, score and reconcile, convert-openms, and sdrf-tools rules when the image has it) on this exact file: the outputs are in ${checks}. Use them for the deterministic_validation and spec_compliance passes and do not run those commands again; re-hash the SDRF only once, at the end, to confirm it did not change. The SDRF is meant for bigbio/sdrf-annotated-datasets. Read the `Rules result:` line of the sdrf-tools rules section: a BLOCKER finding there is a failing finding, and INCOMPLETE means the check did not finish, so deterministic_validation cannot pass on it. Only when ${checks} says sdrf-tools rules is not available (the image lacks the command) does this override the skill's rule on required validation for this one check: note it, do not fail deterministic_validation for it, and check the organism part by hand (never `not available`, `cell culture`, `cell line` or `cell`; a cell line gets its tissue of origin), reporting a violation as a finding. When no source gives the organism part, fail the SDRF and say that it needs manual curation; do not accept a guessed tissue. A BLOCKER in the sample identity section of ${checks} (one source name carrying several biological replicate values) is a failing finding: independent biological replicates need distinct source names. A BLOCKER in the labelling section (every row says label free although the SDRF's modifications, the record's quantification method or a deposited search-parameter file name TMT, iTRAQ or SILAC) is also a failing finding: check the methods and either require the label and channel rows or accept label free with the evidence that the labelling was not applied. A BLOCKER in the experimental design section (a word in the data-file names that splits the runs but appears in no column, a factor that is a sample identifier, or four or more runs with identical characteristics and no factor) is a failing finding unless the SDRF or the evidence shows that the study has no such contrast: check the paper's methods and figure legends for the compared variables (genotype, treatment, time, enrichment or control, cross-linking) and require them as characteristics and factor values, with unrecoverable run assignments left as not available." : "The pipeline did not provide its deterministic checks. Run sdrf-tools rules only if `sdrf-tools rules --help` succeeds; if it does not, the image lacks it: note that, do not fail deterministic_validation for it, and check the organism part by hand (never `not available`, `cell culture`, `cell line` or `cell`; a cell line gets its tissue of origin)."}
    A BLOCKER in the channel map source section of ${checks ?: 'the checks'} (the evidence manifest says the channel-to-sample map is inferred or not stated) is a failing finding. Independently of that section, for every multiplexed SDRF (TMT, iTRAQ, SILAC, dimethyl) trace each channel's sample to the source that states it: the paper or its supplement, the PRIDE record, a deposited sample sheet, or per-channel sample names in deposited result files. A map inferred from reporter intensities, fold-change direction, the order of channels or files, or from what fits the design is a guess, not a source: fail the SDRF and say that it needs manual curation. A channel left `not available` because no source states its sample is honest but incomplete: fail it the same way.
    `not available` for a mass tolerance that no source states is correct, not a finding, even though convert-openms then cannot read it; a tolerance value that no source states is an important finding.
    Every turn is a call to a shared, saturated model, so keep turns few: combine independent lookups (greps, jq queries, file reads, ontology lookups) into one shell command per turn, and read only the parts of large files that a check needs.
    Write the report to ${pxd}.review.json. Add `confidence` (0 to 1). Copy the precheck into
    `coverage` unless it has an `error`. Before finishing, verify `${pxd}.review.json` parses as valid
    JSON with `python3 -m json.tool ${pxd}.review.json > /dev/null` and fix any syntax error.
    Do not ask questions.
    """
}
