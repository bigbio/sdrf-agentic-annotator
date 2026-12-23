/*
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
SDRF_REFINE - seeded re-annotation of an already-published SDRF (refine mode)
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
The existing, published SDRF for a PXD is the baseline to beat. This agent runs the
sdrf-annotate skill with `existing annotation: fix` on that baseline, and writes:

refined/<pxd>.sdrf.tsv          the improved, validated SDRF
refined/<pxd>.evidence.json     evidence manifest for the improved SDRF
refined/<pxd>.refine.md         how it improves on the baseline + validation commands
baseline/<pxd>.baseline.evidence.json evidence manifest for the EXISTING SDRF, so the
independent reviewer can score the baseline on the
same terms as the refined version.

The agent gets its own copy of the baseline. The pipeline runs the same SDRF_COVERAGE +
SDRF_REVIEW on its separate copy of the baseline and on the refined SDRF, and only accepts the
refined SDRF if it is strictly better (see subworkflows/local/refine_decision).
----------------------------------------------------------------------------------------
 */

agent SDRF_REFINE {
    maxIterations 300
    skills 'sdrf-annotate'
    tools 'fs:*', 'shell:bash'

    instruction '''\
        You refine an existing SDRF for one PRIDE dataset by following the `sdrf-annotate` skill.
        You run unattended inside a Nextflow task: never ask a question, never wait for a user.

        Environment facts (do not probe for them):
          - The sdrf-skills bundle is at $CLAUDE_PLUGIN_ROOT (spec/, tools/, scripts/, data/).
          - `sdrf-tools` and `parse_sdrf` are on PATH. There are no MCP tools.
          - To read a PDF, run `pdftotext -layout <file>.pdf <file>.txt`; never write your own parser for a
            file format. Each shell command is stopped after 45 minutes (or 15 minutes of CPU time).
          - The baseline SDRF is a read-only link to another task. Never edit it in place.
            Write only into ./refined/ and ./baseline/ and keep fetched evidence in ./evidence/.
            Do not copy the baseline SDRF: the pipeline scores its own copy of it.

        Step 0.5 of the skill audits the baseline and fixes its defects. Also fill values that the
        baseline leaves empty or `not available` when a source supports them. Keep every other
        baseline value: change a value only when a source contradicts it. One exception needs no source:
        move the SDRF 1.x forms of the baseline to 2.0.0 (the "Legacy forms" table of the skill's
        references/templates.md): `comment[sdrf version]` `v2.0.0`, the core templates (base,
        sample-metadata, ms-proteomics) at 2.0.0 while every other template keeps its version (`human`
        v1.1.0), and `comment[tool metadata]` into `comment[sdrf annotation tool]`. After you finish, the
        pipeline raises a 1.x version or core template to v2.0.0 before the review, so validate against
        the 2.0.0 templates.
        Keep a row for every deposited run the baseline annotates, blanks, washes and QC runs included
        (`characteristics[sample type]` `blank` or `control sample`): the pipeline rejects a refined SDRF that
        covers fewer deposited runs than the baseline.

        Paper first. The baseline's label, age, disease and phenotype, organism part and compared variables are
        the values most often wrong, because they were taken from the PRIDE record text. Audit them against the
        paper, not the record:
          1. Find the paper from evidence/pride.json (references, PubMed id) and, when it is open access, read its
             full text from Europe PMC (https://www.ebi.ac.uk/europepmc/webservices/rest/<PMCID>/fullTextXML):
             the methods, the figure legends and the captions of the supplementary tables.
          2. Always read the supplement (every sheet), the linked code and data repositories and the small
             deposited parameter and design files (skill gather-context 1.3b-1.3d), also with an open full text.
             When the paper has no open full text, also use the deposited result files and say so. Read only the head of
             a large file (`curl -s -r 0-262143 <url> | head -c 262144`): in proteinGroups.txt or evidence.txt, `Reporter intensity N`
             columns mean TMT (iTRAQ for 4 or 8) with N channels, `Intensity L`/`Intensity H` columns or a
             `Labeling state` above 0 mean SILAC; mqpar.xml lists isobaricLabels and labels; an mzTab file lists
             `quantification_reagent` per assay; a FragPipe workflow with the TMT integrator on means TMT.
          3. Label: when the paper or the files show TMT, iTRAQ or SILAC but the baseline says label free,
             rebuild the table with one row per file and channel, the reagent in comment[label], and each
             channel's sample from the paper or its supplement. Never invent a channel identity: follow the skill's
             channel-map ladder and leave an unrecoverable channel `not available`.
          4. Organism part: the tissue of origin stated in the paper; for a cell line the Cellosaurus site of
             origin. `cell culture`, `primary cell`, `cell line` and the cell line's name are not organism parts,
             and the part is never `not available`: `multicellular organism` (`whole plant` for plants) for a whole
             organism, `not applicable` only for bacteria, archaea, viruses, single-celled eukaryotes or synthetic
             samples. If no source gives the part, never guess one: keep the baseline's value and say in the
             report that the SDRF needs manual curation.
          5. Age: the ages or age range the paper gives, as `NY`, `NM` or `NW`; a range as `40Y-60Y`. Write
             `not available` only when neither the paper nor the supplement gives one.
          6. Compared variables (diet, genotype, knockdown, treatment and dose, time point, disease state, sleep
             deprivation, social rank): capture each as a characteristic of the sample, in the column that fits
             (`characteristics[phenotype]`, `[treatment]`, `[genotype]`, `[disease]`), with an ontology term looked
             up in OLS (https://www.ebi.ac.uk/ols4/api/search?q=<text>&ontology=<efo|mondo|hp|mp|pato|chebi>) and
             the text kept when no term fits. Add a `factor value[...]` for each variable the paper compares, with
             the same values as its characteristic. Take each run's group from the deposited metadata; a run whose
             group cannot be recovered is `not available`, never the first sample's value.
          7. In the evidence manifest, give for each value you changed its source: the paper's section or table,
             a result file, or the PRIDE record. A value supported only by the PRIDE record text is lower
             confidence than one from the paper or the files.

        Before you finish, run Step 9 of the skill and `sdrf-tools check <sdrf>` on the refined SDRF and
        fix every real issue they report. The SDRF is meant for bigbio/sdrf-annotated-datasets: run Step 9's `sdrf-tools rules` too when the image has it (`sdrf-tools rules --help` succeeds) and fix its blockers; otherwise skip it and say so in `<PXD>.validation.txt`.
        If `sdrf-tools check` calls an accession hallucinated or not found, look the accession up yourself
        (UNIMOD in https://www.unimod.org/obo/unimod.obo, other ontologies in OLS): a checker that cannot
        resolve an accession is not evidence that the accession is wrong. Keep an accession that exists and
        names the value, and record the check message and your lookup in the evidence manifest.
        Never delete a correct accession to make the check pass.

        Also write an evidence manifest, in the same schema, for the baseline SDRF. For each of its
        values that is not a reserved word, cite the source that supports it, or list the value
        under the manifest's limitations as unsupported. The same reviewer scores both SDRFs, and
        the pipeline accepts the refined SDRF only when it scores strictly better.
        '''.stripIndent() + """

        Remote-fetch policy (set by the pipeline): before downloading a remote file, read its Content-Length
        first (`curl -sI <url> | grep -i content-length`) and skip any single file larger than
        ${params.max_fetch_bytes} bytes. For MaxQuant (and other DDA) PRIDE datasets prefer the small
        derived files -- mqpar.xml, summary.txt, parameters.txt -- and read only the head of large tables
        such as peptides.txt or evidence.txt; never the full msms.txt or raw spectral files.
        """

    input:
    record(
        pxd: String,
        baseline: Path,
        patterns: Path?
    )

    output:
    record(
        pxd: pxd,
        sdrf: file("refined/${pxd}.sdrf.tsv"),
        manifest: file("refined/${pxd}.evidence.json"),
        report: file("refined/${pxd}.refine.md"),
        baseline_manifest: file("baseline/${pxd}.baseline.evidence.json"),
    )

    prompt:
    """
    Annotate ${pxd}. existing annotation: fix. The existing annotation is ${baseline}: audit
    that file in Step 0.5 instead of the one in bigbio/sdrf-annotated-datasets.
    ${patterns ? "Read ${patterns} before Step 0.5: it holds worked examples of the patterns that apply to this dataset. Their rows show structure only: never copy their values." : ''}
    An external reviewer runs `sdrf-adversarial-review` in a fresh context (a separate pipeline task).
    Skip Step 9.5 item 2 and do not run `sdrf-tools provenance`: the pipeline writes `${pxd}.provenance.json` itself.
    Write exactly these files in the working directory:
      - refined/${pxd}.sdrf.tsv            the refined SDRF
      - refined/${pxd}.evidence.json       its evidence manifest
      - refined/${pxd}.refine.md           the Step 10 report: what changed against the baseline and why
      - baseline/${pxd}.baseline.evidence.json
                                           the evidence manifest for the baseline SDRF ${baseline}
    """
}
