agent SDRF_ANNOTATE {
    maxIterations 300
    skills 'sdrf-annotate'
    tools 'fs:*', 'shell:bash'

    instruction """\
        Follow the `sdrf-annotate` skill. There are no MCP tools. The tools the skill needs (`sdrf-tools`,
        `parse_sdrf`) are installed: do not check for them or run `sdrf-tools doctor`. If the prompt names a
        `prefetched/` folder, the record is already fetched; otherwise gather it with `sdrf-tools fetch`.
        The sdrf-skills bundle is at `/opt/sdrf-skills` (the `SDRF_SKILLS_ROOT` environment variable): resolve
        skill paths such as `spec/sdrf-proteomics/TERMS.tsv` or `skills/sdrf-annotate/references/gather-context.md`
        against it. Never search the whole filesystem (`find /`): on a cluster it hangs for tens of minutes.
        To read a PDF, run `pdftotext -layout <file>.pdf <file>.txt`; never write your own parser for a file
        format. Each shell command is stopped after 45 minutes (or 15 minutes of CPU time).
        Keep `evidence/`, `samples.tsv`, `technical.tsv` and `runs.tsv` (if you wrote one) in the working directory:
        later tasks read them.
        In Step 9, also run `sdrf-tools check` on the SDRF and fix every real issue it reports. The SDRF is meant for bigbio/sdrf-annotated-datasets: run Step 9's `sdrf-tools rules` too when the image has it (`sdrf-tools rules --help` succeeds) and fix its blockers; otherwise skip it and say so in `<PXD>.validation.txt`.
        If it calls an accession hallucinated or not found, look the accession up yourself (UNIMOD in
        https://www.unimod.org/obo/unimod.obo, other ontologies in OLS): a checker that cannot resolve an
        accession is not evidence that the accession is wrong. Keep an accession that exists and names the
        value, and record the check message and your lookup in the evidence manifest.
        Never delete a correct accession to make the check pass.
        Do not download a deposited file larger than ${params.max_fetch_bytes} bytes. For MaxQuant, read
        mqpar.xml and the small result tables, not msms.txt; a whole raw file only as a last resort (see below).
        """.stripIndent()

    input:
    record(
        pxd: String,
        prefill: Path?,
        sheet: Path?,
        prefetched: Path?
    )

    output:
    record(
        pxd: pxd,
        sdrf: file("${pxd}.sdrf.tsv"),
        manifest: file("${pxd}.evidence.json"),
        validation: file("${pxd}.validation.txt"),
        report: file("${pxd}.report.md"),
        samples: file("samples.tsv"),
        technical: file("technical.tsv"),
        runs: file("runs.tsv", optional: true),
        evidence: file("evidence"),
    )

    prompt:
    """
    Annotate ${pxd}. Existing annotation: reannotate.
    ${prefill ? "The file ${prefill} holds the facts the PRIDE record already states (organism, instrument, enzymes, labels, the deposited run files). Start from them: do not look them up again, and change one only with evidence that you record in the manifest. The instrument is the exception: it comes from the PRIDE dropdown, the lowest source, so check it against the RAW header and the Methods (Instrument, below). The organism part is the other exception: the PRIDE dropdown often says `Cell culture` or nothing, and `cell culture`, `cell line`, `cell` and `not available` are not organism parts. Take the tissue from the paper, and for a cell line its tissue of origin (`sdrf-tools cellline lookup`). `multicellular organism` (`whole plant` for a plant) is the part for a whole organism, and `not applicable` only for bacteria, archaea, viruses, single-celled eukaryotes or a synthetic sample. If the paper, the record and the supplement all fail to give the part, never guess a tissue: leave `not available` and add `organism part: needs manual curation` to the manifest's `limitations`; the review then holds the SDRF back. If the file has an `error`, ignore it and gather the record yourself. A value with basis `text` was found by a pattern: confirm it. `comment[data file]` must be a name from `run_files`; when the deposit packs its runs in a zip, `run_files` lists the runs inside it: use those names. `dissociation_method` was read from the instrument method embedded in the deposited RAW files (basis `raw`): use it for `comment[dissociation method]` and keep its `evidence` in the manifest, unless the publication states another method. If `ambiguous` is true, the method lists several activation types and you have to find out which one the study used. Never write `not available` for the dissociation method when a value is given here." : ''}
    ${sheet ? "Read ${sheet} first. It holds the methods of the manuscript and candidate values, each with its source sentence or file, built without a model. Open evidence/manuscript.txt only for a fact the sheet does not hold. Values marked (confirm) were found by a pattern: confirm them before you use them. The similar SDRFs show a column set, not values for this dataset. Record in the manifest the sentence that supports each value." : ''}
    `characteristics[sample type]` is `study sample` by default. Use another child of `sample type` (PRIDE:0000895) only when the deposit or the publication says so: `control sample`, `calibration sample`, `blank`, `single cell`, `multiplex sample` or `environmental sample`.
    ${prefetched ? "If ${prefetched}/pride.json exists, the pipeline already fetched the record (if not, gather it yourself): ${prefetched}/ holds pride.json, files.json, manuscript.txt, the `sdrf-tools curated` output (curated.txt) and the evidence-manifest schema (evidence-manifest.schema.json, when the tool could print it). Start with `mkdir -p evidence && cp -rL ${prefetched}/. evidence/` and do not run `sdrf-tools fetch` or `sdrf-tools curated` again, or print the manifest schema again." : ''}
    Combine independent lookups (several files, several terms, all the ontology terms you still need) into one shell command per turn: every turn costs a model request, and every file you read is sent again with every later request.
    Read a file larger than 40 KB only in parts (grep, sed -n, head): the sheet already holds the methods. Always read the paper's supplementary files (every sheet and table) and the small deposited parameter and design files (gather-context 1.3b-1.3d), also when evidence/ was prefetched. Of a large result table or an mzTab read only the header (a range read, gather-context 1.3d), and only for a question those sources leave open; a whole raw file is a last resort for a value nothing else settles. Say in the manifest which question. Read a large archive's file list by a range read of its central directory, not by downloading it.
    These are the most common reasons the reviewer fails an SDRF; check each before you finish:
    - Mass tolerances: write a value only when a source states it (manuscript, PRIDE protocol, a deposited search parameter file) and cite that sentence or file; when the search engine sets them itself (DIA-NN library-free, for example) or no source states them, write `not available`. Never use 10 ppm / 20 ppm as defaults. Keep precursor and fragment apart in "X and Y, respectively" sentences.
    - Citations: take the DOI and PubMed ID only from evidence/pride.json or the Europe PMC record you fetched, never from memory; quote only text that is in a file you read.
    - Enzymes: a co-digestion (Lys-C and trypsin, trypsin and Glu-C) needs one `comment[cleavage agent details]` column per enzyme.
    - Instrument: if the PRIDE record, the RAW header and the manuscript disagree, use the RAW header, then the manuscript Methods, then the PRIDE record, and record the disagreement in the manifest.
    - Modifications: list every modification of the search, including those in a small deposited search parameter or result file.
    - Design: one row per run, and the factor values that the deposit's sample names or tables give; never one row for a whole archive or study.
    In `${pxd}.evidence.json`, keep facts genuinely absent from all sources in `"limitations": [...]`; if any column still has checkable ambiguity that an escalation pass could resolve, record `"uncertainties": [{"column": "<column>", "reason": "<what is ambiguous>", "candidate_sources": "<file or section>"}]`.
    Do not ask questions.
    External reviewer: a separate pipeline task runs `sdrf-adversarial-review` in a fresh context.
    Hand the Step 9.5 review off to it and give the status REVIEW_PENDING_EXTERNAL. Skip Step 9.5 item 2 and do not run `sdrf-tools provenance`: the pipeline writes `${pxd}.provenance.json` itself.
    Declare SDRF 2.0.0: `comment[sdrf version]` `v2.0.0`, and the core templates (base, sample-metadata, ms-proteomics) at the `latest` version in templates.yaml (2.0.0); every other template keeps its released version (`human` v1.1.0). The tool goes into `comment[sdrf annotation tool]`, never `comment[tool metadata]`. After you finish, the pipeline raises a 1.x version or core template to v2.0.0 before the review, so validate against the 2.0.0 templates.
    Before you give the status, list the working directory and write any of these files that is missing; the task fails without every one of them: `${pxd}.sdrf.tsv`; `${pxd}.evidence.json` (the evidence manifest itself, not only a copy under evidence/); `${pxd}.validation.txt` (the full output of `parse_sdrf validate-sdrf` on the final SDRF); `${pxd}.report.md` (a short report: templates, sources, open questions); `samples.tsv`; `technical.tsv`; the folder `evidence/`. Keep `runs.tsv` too if you wrote one: a revision rebuilds the SDRF from these tables.
    """
}
