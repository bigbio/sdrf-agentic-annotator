include { validateParameters ; paramsSummaryLog ; samplesheetToList } from 'plugin/nf-schema'

/*
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
SUBWORKFLOW TO INITIALISE PIPELINE
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
 */

workflow PIPELINE_INITIALISATION {
    take:
    input // string: path to the samplesheet

    main:
    validateParameters()
    log.info(paramsSummaryLog(workflow))

    // samplesheetToList returns one list per row in schema column order (pxd, ref_sdrf, ref_dir),
    // with ref_sdrf and ref_dir as Paths. An empty or absent column comes back as an empty list.
    ch_samplesheet = channel.fromList(samplesheetToList(input, "${projectDir}/assets/schema_input.json"))
        .map { row -> record(pxd: row[0] as String, ref_sdrf: row[1] ?: null, ref_dir: row[2] ?: null) }

    emit:
    samplesheet = ch_samplesheet // records: pxd, ref_sdrf (refine mode), ref_dir (review-existing mode); Path or null
}

/*
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
SUBWORKFLOW FOR PIPELINE COMPLETION
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
 */

workflow PIPELINE_COMPLETION {
    take:
    summary // path: summary.tsv or refine_summary.tsv, both with `pxd`, `final_verdict` and `final_output` columns

    main:
    // A final FAIL is a content outcome, not an infrastructure error: warn, and stop only on request
    summary.subscribe { tsv ->
        def rows = readSummary(tsv)
        def noReview = rows.findAll { r -> r.final_verdict == 'NO_REVIEW' }.collect { r -> r.pxd }
        def notPass = rows.findAll { r -> !(r.final_verdict in ['PASS', 'LOW_CONF', 'NO_REVIEW']) }.collect { r -> r.pxd }
        def lowConf = rows.findAll { r -> r.final_verdict == 'LOW_CONF' }.collect { r -> r.pxd }
        def notStamped = rows.findAll { r -> r.final_output == 'failed' }.collect { r -> r.pxd }
        if (notPass) {
            log.warn(
                "Final review did not pass for ${notPass.size()} PXD(s): ${notPass.join(', ')}. " + "This is a content outcome, not an infrastructure error. See ${tsv.name} and review reports."
            )
        }
        if (noReview) {
            log.warn(
                "The re-review of the revised SDRF did not finish for ${noReview.size()} PXD(s): ${noReview.join(', ')}. " + "A task failed and was skipped, so the revised files have no verdict. This is an infrastructure failure, not a content outcome."
            )
        }
        if (lowConf) {
            log.warn(
                "Final verdict is LOW_CONF for ${lowConf.size()} PXD(s): ${lowConf.join(', ')}. " + "Accepted and passed on; revisit if you want a stronger annotation."
            )
        }
        if (notStamped) {
            log.warn(
                "The stamp step failed for ${notStamped.size()} PXD(s): ${notStamped.join(', ')}. " + "Their SDRF passed review but has no final/ folder: the stamped SDRF did not validate, the stamp changed other columns, or the provenance check failed. See the SDRF_STAMP error in the log."
            )
        }
        if (isTrue(params.exit_on_review_fail) && (notPass || noReview || notStamped)) {
            def failed = notPass + noReview + notStamped
            error(
                "exit_on_review_fail requested and ${failed.size()} PXD(s) have a non-PASS final verdict or no final output: ${failed.join(', ')}. " + "This is an intentional exit-on-content-fail; a PXD whose re-review did not finish, or whose stamp step failed, counts as not passed."
            )
        }
    }
}

/*
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
FUNCTIONS
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
 */

// Verdict and confidence of a review report written by an agent. A report the pipeline cannot
// read (e.g. JSON wrapped in a markdown code fence that is not JSON inside) is a FAIL with a
// warning, never a crash of the whole run. The verdict is upper-cased, so `pass` is a PASS.
def readReview(review) {
    def text = review.text.trim()
    if (text.startsWith('```')) {
        text = text.replaceFirst('^```[A-Za-z]*', '').replaceFirst('```$', '').trim()
    }
    def json = null
    try {
        json = new groovy.json.JsonSlurper().parseText(text)
    }
    catch (e: Exception) {
        log.warn("Cannot parse the review report ${review}: ${e.message}. Counting it as FAIL.")
    }
    if (!(json instanceof Map)) {
        return [verdict: 'FAIL', confidence: -1.0d]
    }
    def verdict = json.verdict ? (json.verdict as String).trim().toUpperCase() : 'FAIL'
    return [verdict: verdict, confidence: toConfidence(json.confidence)]
}

// The files of an existing annotation for --review_existing: a folder laid out like an annotate
// task's output (<pxd>.sdrf.tsv, <pxd>.evidence.json, <pxd>.validation.txt, <pxd>.report.md,
// samples.tsv, technical.tsv, evidence/). The SDRF is required; any other file that is missing is
// null (the review needs the manifest, so the workflow skips a folder without one).
def existingSdrf(pxd, dir) {
    def d = file(dir as String)
    def sdrf = d.resolve("${pxd}.sdrf.tsv")
    if (!sdrf.exists()) {
        error("--review_existing: ${sdrf} does not exist")
    }
    return [
        pxd: pxd,
        sdrf: sdrf,
        manifest: fileIfExists(d, "${pxd}.evidence.json"),
        validation: fileIfExists(d, "${pxd}.validation.txt"),
        report: fileIfExists(d, "${pxd}.report.md"),
        samples: fileIfExists(d, 'samples.tsv'),
        technical: fileIfExists(d, 'technical.tsv'),
        evidence: fileIfExists(d, 'evidence'),
    ]
}

// The prideQC annotations.tsv files of a PXD, from `--qc_index`: a folder of <PXD>.tsv files, one file
// path per line (absolute, or relative to the index folder). Paths that do not exist are dropped. An empty
// set when there is no index or no list for the PXD, so the QC is optional per dataset.
def qcFiles(pxd, indexDir) {
    if (!indexDir) {
        return [] as Set
    }
    def list = file(indexDir as String).resolve("${pxd}.tsv")
    if (!list.exists()) {
        return [] as Set
    }
    return list.readLines().collect { line -> line.trim() }.findAll { line -> line }.collect { line -> line.startsWith('/') ? file(line) : list.parent.resolve(line).normalize() }.findAll { f -> f.exists() } as Set
}

// The deliverable check of SDRF_PREFILL (bin/sdrf_deliverable.py): [deliverable: boolean, reason: string].
// A missing or unreadable check counts as deliverable, so it never drops a dataset.
def readDeliverable(path) {
    try {
        def json = new groovy.json.JsonSlurper().parseText(file(path as String).text)
        return [deliverable: json.deliverable != false, reason: (json.reason ?: '') as String]
    }
    catch (_e: Exception) {
        return [deliverable: true, reason: 'the check could not be read']
    }
}

// The provenance record published next to an SDRF (<stem>.provenance.json, the name sdrf-tools gives it), or
// null: refine mode continues it when the samplesheet's ref_sdrf has one.
def publishedRecord(sdrf) {
    if (!sdrf) {
        return null
    }
    def f = file(sdrf as String)
    def name = f.name.toLowerCase().endsWith('.sdrf.tsv') ? f.name.substring(0, f.name.length() - '.sdrf.tsv'.length()) : f.baseName
    return fileIfExists(f.parent, "${name}.provenance.json")
}

def fileIfExists(dir, name) {
    def f = dir.resolve(name as String)
    return f.exists() ? f : null
}

// Reviewer confidence as a number in 0..1, or -1 when it is missing or not a number in 0..1
def toConfidence(value) {
    try {
        def c = (value as String).toDouble()
        return (c >= 0 && c <= 1) ? c : -1.0d
    }
    catch (_e: Exception) {
        return -1.0d
    }
}

// A PASS below the confidence gate, or without a confidence, is accepted but flagged LOW_CONF
def gateVerdict(verdict, confidence, gate) {
    if (verdict == 'PASS' && gate > 0 && confidence < gate) {
        return 'LOW_CONF'
    }
    return verdict
}

// Fraction of the deposited runs that the SDRF annotates (or null) and the error, if any, of a
// SDRF_COVERAGE report (the `coverage` block of `sdrf-tools audit-existing --json`)
def readCoverage(coverage) {
    if (!coverage) {
        return [fraction: null, error: null]
    }
    try {
        def json = new groovy.json.JsonSlurper().parseText(coverage.text)
        def fraction = json.fraction != null ? (json.fraction as String).toDouble() : null
        return [fraction: fraction, error: json.error ?: null]
    }
    catch (_e: Exception) {
        return [fraction: null, error: null]
    }
}

// Coverage column of summary.tsv: `unverifiable` when the deposit could not be read, else the fraction or `n/a`
def coverageLabel(coverage) {
    if (coverage.error) {
        return 'unverifiable'
    }
    return coverage.fraction != null ? coverage.fraction as String : 'n/a'
}

// Verdict, confidence and coverage of one reviewed SDRF, as compared by the refine gate
def scoreOf(reviewed) {
    def review = readReview(reviewed.review)
    def coverage = readCoverage(reviewed.coverage)
    return [verdict: review.verdict, confidence: review.confidence, coverage: coverage.fraction, coverage_label: coverageLabel(coverage)]
}

// Accept the refined SDRF only if it is strictly better than the baseline:
//   - refined must PASS the independent adversarial review,
//   - refined coverage must be measurable and not worse than baseline,
//   - and either the baseline did not PASS (FAIL -> PASS) or the refined confidence is higher.
def isBetter(base, refined) {
    if (refined.verdict != 'PASS') {
        return false
    }
    // A refined SDRF whose coverage cannot be measured is accepted only when the baseline's cannot be either
    if (refined.coverage == null && base.coverage != null) {
        return false
    }
    if (base.coverage != null && refined.coverage != null && refined.coverage < base.coverage) {
        return false
    }
    if (base.verdict != 'PASS') {
        return true
    }
    return refined.confidence > base.confidence
}

// Rows of a summary TSV as maps keyed by its header
def readSummary(tsv) {
    def lines = tsv.readLines().findAll { line -> line.trim() }
    if (!lines) {
        return []
    }
    def header = lines[0].split('\t') as List
    return lines.drop(1).collect { line -> [header, line.split('\t', -1) as List].transpose().collectEntries() }
}

// final_output of a stamped SDRF, from its <pxd>.provenance_check.txt: `stamped_unchecked` when the image's
// sdrf-tools has no provenance command (the check file says it was skipped), else `stamped`
def finalOutput(check) {
    return check && file(check as String).text.startsWith('Skipped') ? 'stamped_unchecked' : 'stamped'
}

// Boolean parameter value. On the command line, `--revise false` arrives as the string 'false'.
def isTrue(value) {
    return (value instanceof Boolean) ? value : ((value as String)?.trim()?.toLowerCase() in ['true', 'yes', '1'])
}

// software_versions.yml: the tool versions from the `versions` topic, plus the agent model and runner image
def softwareVersionsToYAML(rows) {
    def versions = rows
        .groupBy { r -> r[0].tokenize(':').last() }
        .collectEntries { process, entries -> [(process): entries.collectEntries { r -> [(r[1]): r[2]] }] }
    def agent = workflow.session.config.agent ?: [:]
    versions['Workflow'] = [
        (workflow.manifest.name): workflow.manifest.version,
        Nextflow: workflow.nextflow.version.toString(),
        agent_model: agent.model,
        agent_api_provider: agent.apiProvider,
        agent_container: agent.container,
    ]
    return new org.yaml.snakeyaml.Yaml().dumpAsMap(versions)
}
