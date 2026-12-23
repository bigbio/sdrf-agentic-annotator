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
    checkCrossFamilyReview()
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
        def notPass = rows.findAll { r -> !(r.final_verdict in ['PASS', 'LOW_CONF', 'NO_REVIEW', 'SKIPPED', 'NO_SDRF']) }.collect { r -> r.pxd }
        def noSdrf = rows.findAll { r -> r.final_verdict == 'NO_SDRF' }.collect { r -> r.pxd }
        def skipped = rows.findAll { r -> r.final_verdict == 'SKIPPED' }.collect { r -> r.pxd }
        def lowConf = rows.findAll { r -> r.final_verdict == 'LOW_CONF' }.collect { r -> r.pxd }
        def notStamped = rows.findAll { r -> r.final_output == 'failed' }.collect { r -> r.pxd }
        def unchecked = rows.findAll { r -> r.final_output == 'stamped_unchecked' }.collect { r -> r.pxd }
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
        if (noSdrf) {
            log.warn(
                "No SDRF reached a review for ${noSdrf.size()} PXD(s): ${noSdrf.join(', ')}. " + "Their annotation or an earlier step failed and was skipped, or the PXD was skipped on purpose (--skip_undeliverable, a review-existing input without its files); see the log. This is not a content outcome."
            )
        }
        if (skipped) {
            log.warn(
                "Refine mode skipped ${skipped.size()} PXD(s) before any agent ran: ${skipped.join(', ')}. " + "Their existing SDRF was not found in bigbio/sdrf-annotated-datasets, or its published provenance record cannot be continued; see the reason in <pxd>/<pxd>.refine_verdict.json or the log."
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
        // Not a failure, even with --exit_on_review_fail: it is what a runner image without the provenance command
        // (before bigbio/sdrf-skills#244) gives every passing PXD. A provenance command that fails is `failed`.
        if (unchecked) {
            log.warn(
                "No provenance record was written or checked for ${unchecked.size()} PXD(s): ${unchecked.join(', ')}. " + "The runner image's sdrf-tools has no provenance command, so their final/ folder has no ${unchecked.size() == 1 ? 'record' : 'records'}, and a dataset pull request of them needs one."
            )
        }
        if (isTrue(params.exit_on_review_fail) && (notPass || noReview || noSdrf || skipped || notStamped)) {
            def failed = notPass + noReview + noSdrf + skipped + notStamped
            error(
                "exit_on_review_fail requested and ${failed.size()} PXD(s) have a non-PASS final verdict or no final output: ${failed.join(', ')}. " + "This is an intentional exit-on-content-fail; a PXD without an SDRF to review, whose re-review did not finish, that refine mode skipped, or whose stamp step failed, counts as not passed."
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
// `recorded` is the verdict that SDRF_PROVENANCE recorded for the review (recordedVerdict): a recorded FAIL
// overrides a PASS report, which sdrf-tools then refused (`refused` is true), so the run routes and summarises
// the review as the provenance check will judge it. A recorded PASS is trusted too, with a warning, when the
// report does not read as a PASS here (sdrf-tools accepted and unwrapped a report that this parser cannot read).
def readReview(review, recorded = null) {
    def text = review.text.trim()
    if (text.startsWith('```')) {
        text = text.replaceFirst('^```[A-Za-z]*', '').replaceFirst('```$', '').trim()
    }
    def json = null
    try {
        json = new groovy.json.JsonSlurper().parseText(text)
    }
    catch (e: Exception) {
        log.warn("Cannot parse the review report ${review}: ${e.message}." + (recorded == 'PASS' ? '' : ' Counting it as FAIL.'))
    }
    def verdict = (json instanceof Map && json.verdict) ? (json.verdict as String).trim().toUpperCase() : 'FAIL'
    def confidence = (json instanceof Map) ? toConfidence(json.confidence) : -1.0d
    if (recorded == 'PASS' && verdict != 'PASS') {
        log.warn("The provenance record holds the review ${review} as a PASS, but the report reads as ${verdict} here. Counting it as the PASS the record holds.")
        return [verdict: 'PASS', confidence: confidence, refused: false]
    }
    def refused = verdict == 'PASS' && recorded == 'FAIL'
    return [verdict: refused ? 'FAIL' : verdict, confidence: confidence, refused: refused]
}

// The verdict SDRF_PROVENANCE recorded for a review record (PASS or FAIL), or null when it wrote no record
// (or the record has no `verdict`, as in unit tests)
def recordedVerdict(rec) {
    try {
        return rec?.verdict ? (rec.verdict as String).trim() : null
    }
    catch (_e: Exception) {
        return null
    }
}

// Why sdrf-tools refused the review report of a review record (SDRF_PROVENANCE `refusal`), or null
def refusalOf(rec) {
    try {
        return rec?.refusal ? (rec.refusal as String).trim() : null
    }
    catch (_e: Exception) {
        return null
    }
}

// The trigger_reason that SDRF_REVISE gets for a PASS report that sdrf-tools refused: `review_refused`, with the
// reason when there is one, so the agent is told that the report, not the SDRF, was refused, and why
def refusedTrigger(refusal) {
    return refusal ? "review_refused: ${refusal}" : 'review_refused'
}

// readReview of a review record, with the verdict that its provenance record holds
def verdictOf(rec) {
    return readReview(rec.review, recordedVerdict(rec))
}

// The files of an existing annotation for --review_existing: a folder laid out like an annotate
// task's output (<pxd>.sdrf.tsv, <pxd>.evidence.json, <pxd>.validation.txt, <pxd>.report.md,
// samples.tsv, technical.tsv, runs.tsv, evidence/). A file that is missing is null; the workflow skips a folder
// without the SDRF or the manifest (the review needs both), with a warning, and summary.tsv lists it as NO_SDRF.
def existingSdrf(pxd, dir) {
    def d = file(dir as String)
    def sdrf = d.resolve("${pxd}.sdrf.tsv")
    if (!sdrf.exists()) {
        return [pxd: pxd, sdrf: null, manifest: null, missing: sdrf.toString()]
    }
    return [
        pxd: pxd,
        sdrf: sdrf,
        manifest: fileIfExists(d, "${pxd}.evidence.json"),
        validation: fileIfExists(d, "${pxd}.validation.txt"),
        report: fileIfExists(d, "${pxd}.report.md"),
        samples: fileIfExists(d, 'samples.tsv'),
        technical: fileIfExists(d, 'technical.tsv'),
        runs: fileIfExists(d, 'runs.tsv'),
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

// The text of a file with one character per byte (ISO-8859-1), so that line endings can be found and changed
// without decoding the file
def byteText(path) {
    def f = (path instanceof java.nio.file.Path) ? path : file(path as String)
    return new String(f.bytes, 'ISO-8859-1')
}

// Whether an SDRF has a line that ends in a CR not followed by LF. The sdrf-tools of an image built before
// sdrf-skills sha-16421b6 reads an SDRF with only CRLF folded, so it cannot diff such an SDRF (the pinned image's
// folds a lone CR like CRLF): LF_LINE_ENDINGS gives it LF line endings before its first review, for every image.
def hasLoneCr(path) {
    return byteText(path).replace('\r\n', '').contains('\r')
}

// The SDRF digest of sdrf-tools (the sha256 of the content with CRLF folded to LF). From sdrf-skills sha-16421b6 on,
// sdrf-tools folds a lone CR too; the two agree for every SDRF without a lone CR, which baseRecordProblem rules out.
def sdrfDigest(path) {
    def folded = byteText(path).replace('\r\n', '\n').getBytes('ISO-8859-1')
    return java.security.MessageDigest.getInstance('SHA-256').digest(folded).encodeHex().toString()
}

// Why refine mode cannot continue the published provenance record `rec` of the existing SDRF `baseline`, or
// null when it can, or when there is no record. The refined SDRF's record must start with the published entries
// and the dataset CI checks it with --base-record, so a record that does not end with the existing SDRF (or
// cannot be read) would fail the stamp step after every agent of the PXD has run. An existing SDRF with a lone
// CR cannot continue its record either: it must keep its bytes, sdrfDigest and bin/sdrf_provenance.py fold only
// CRLF, and the sdrf-tools of an image built before sdrf-skills sha-16421b6 (still allowed in a custom config)
// cannot diff it, so the stamp step would fail after every agent had run.
def baseRecordProblem(baseline, rec) {
    if (!rec) {
        return null
    }
    def f = (rec instanceof java.nio.file.Path) ? rec : file(rec as String)
    def entries = null
    try {
        // A byte order mark is allowed, as sdrf-tools reads the record as utf-8-sig
        def json = new groovy.json.JsonSlurper().parseText(f.getText('UTF-8').replaceFirst('^\uFEFF', ''))
        entries = (json instanceof Map) ? json.entries : null
    }
    catch (e: Exception) {
        return "its provenance record ${f.name} cannot be read as JSON (${e.message})"
    }
    if (!(entries instanceof List) || !entries || !(entries.last() instanceof Map)) {
        return "its provenance record ${f.name} has no entries"
    }
    if (hasLoneCr(baseline)) {
        return "it has CR line endings, which an sdrf-tools before sdrf-skills sha-16421b6 cannot diff, and the refined SDRF's record must continue its published record unchanged"
    }
    def digest = sdrfDigest(baseline)
    def last = entries.last().sha256_after
    if (last != digest) {
        return "its provenance record ${f.name} does not end with it (the last entry's sha256_after is ${last}, the SDRF's digest is ${digest})"
    }
    return null
}

// The SDRF of bigbio/sdrf-annotated-datasets that refine mode fetches for `pxd`, from the listing `sdrfs` of
// SDRF_DATASETS_TREE (owner and path per line, by the rule of `sdrf-tools curated`): [sdrf: <path>], or
// [problem: <why not>] when the PXD has no SDRF there, or has several and none is datasets/<PXD>/<PXD>.sdrf.tsv.
// Such a PXD is skipped, so the other PXDs of the run carry on. A path with other characters than letters, digits
// and `._/+-` is left out, as SDRF_FETCH_BASELINE puts it in its shell script.
def datasetsSdrf(pxd, sdrfs) {
    def acc = (pxd as String).toUpperCase()
    def files = file(sdrfs as String).readLines().collect { line -> line.split('\t', 2) }.findAll { p -> p.size() == 2 && p[0] == acc && p[1] ==~ /[A-Za-z0-9._\/+-]+/ }.collect { p -> p[1] }
    if (!files) {
        return [sdrf: null, problem: "bigbio/sdrf-annotated-datasets has no SDRF for ${acc}. Refine mode needs one: set ref_sdrf in the samplesheet, or annotate ${acc} without --refine."]
    }
    def named = "datasets/${acc}/${acc}.sdrf.tsv".toString()
    if (named in files) {
        return [sdrf: named, problem: null]
    }
    if (files.size() == 1) {
        return [sdrf: files[0], problem: null]
    }
    return [sdrf: null, problem: "bigbio/sdrf-annotated-datasets has ${files.size()} SDRFs for ${acc} and none is ${acc}.sdrf.tsv (${files.join(', ')}). Set ref_sdrf in the samplesheet to choose one."]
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
    def review = verdictOf(reviewed)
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

// Safely access optional manifest field on review records (unit tests may omit manifest)
def manifestOf(rec) {
    if (!rec) {
        return null
    }
    try {
        return rec.manifest
    }
    catch (_e: Exception) {
        return null
    }
}

// Count non-empty entries in <pxd>.evidence.json `uncertainties` array (0 when absent or unreadable)
def readUncertainties(manifest) {
    if (!manifest) {
        return 0
    }
    try {
        def f = (manifest instanceof java.nio.file.Path) ? manifest : file(manifest as String)
        if (!f.exists()) {
            return 0
        }
        def json = new groovy.json.JsonSlurper().parseText(f.text)
        if (json instanceof Map && json.uncertainties instanceof List) {
            return (json.uncertainties as List).findAll { item -> item != null && item.toString().trim() }.size()
        }
        return 0
    }
    catch (_e: Exception) {
        return 0
    }
}

// Bi-directional Stage-3 escalation router: escalate on FAIL, PASS below confidence threshold, or non-empty manifest uncertainties.
// A PASS report that the provenance record holds as a FAIL (`recorded`, see readReview) escalates as `review_refused`.
def escalationTrigger(reviewPath, manifestPath, confThreshold, checkUncertainty, recorded = null) {
    def rev = readReview(reviewPath, recorded)
    def uncCount = readUncertainties(manifestPath)
    def reasons = []
    if (rev.verdict != 'PASS') {
        reasons << (rev.refused ? 'review_refused' : 'fail')
    }
    else {
        if (confThreshold > 0 && rev.confidence < confThreshold) {
            reasons << 'low_conf'
        }
        if (checkUncertainty && uncCount > 0) {
            reasons << 'uncertainties'
        }
    }
    return [
        escalate: !reasons.isEmpty(),
        reason: reasons ? reasons.join('+') : 'none',
        verdict: rev.verdict,
        confidence: rev.confidence,
        uncertainties: uncCount,
    ]
}

// Monotonic regression guard for escalated revisions (judges only verdict, run coverage,
// reviewer confidence, and resolved uncertainties — never penalises resetting unverified guesses to `not available`).
def chooseNonRegressing(prev, cand, candStage = 'revised', fallbackStage = 'fallback_initial', covMin = 0.95) {
    def pScore = scoreOf(prev)
    if (!cand) {
        return (pScore.verdict == 'PASS')
            ? [chosen: prev, stage: fallbackStage]
            : [chosen: null, stage: 'no_review']
    }
    if (pScore.verdict != 'PASS') {
        def cFailScore = scoreOf(cand)
        // Coverage that could not be measured (a failed PRIDE lookup) is no evidence of a regression for a revision
        // that passed its review; for one that did not pass, it does not show the revision is better either.
        def unmeasured = cFailScore.coverage == null
        if (covMin > 0 && pScore.coverage != null && pScore.coverage >= covMin && (unmeasured ? cFailScore.verdict != 'PASS' : cFailScore.coverage + 1e-6 < covMin)) {
            return [chosen: prev, stage: fallbackStage]
        }
        if (pScore.coverage != null && (unmeasured ? cFailScore.verdict != 'PASS' : (cFailScore.verdict != 'PASS' && cFailScore.coverage + 1e-6 < pScore.coverage))) {
            return [chosen: prev, stage: fallbackStage]
        }
        return [chosen: cand, stage: candStage]
    }
    def cScore = scoreOf(cand)
    if (cScore.verdict != 'PASS') {
        return [chosen: prev, stage: fallbackStage]
    }
    if (pScore.coverage != null && (cScore.coverage == null || cScore.coverage < pScore.coverage)) {
        return [chosen: prev, stage: fallbackStage]
    }
    def pUnc = readUncertainties(manifestOf(prev))
    def cUnc = readUncertainties(manifestOf(cand))
    if (cScore.confidence > pScore.confidence || (cScore.confidence >= pScore.confidence && cUnc < pUnc)) {
        return [chosen: cand, stage: candStage]
    }
    return [chosen: prev, stage: fallbackStage]
}

// Underlying model family of a `<provider>/<model>` identifier, even when routed behind one gateway (bedrock/, ebi/, openrouter/)
def modelFamily(modelStr) {
    if (!modelStr) {
        return 'unknown'
    }
    def lower = (modelStr as String).trim().toLowerCase()
    if (lower.contains('claude') || lower.contains('anthropic')) {
        return 'anthropic'
    }
    if (lower.contains('grok') || lower.contains('xai') || lower.contains('x-ai')) {
        return 'xai'
    }
    if (lower.contains('glm') || lower.contains('zai') || lower.contains('zhipu')) {
        return 'zai'
    }
    if (lower.contains('deepseek')) {
        return 'deepseek'
    }
    if (lower.contains('neon')) {
        return 'neon'
    }
    if (lower.contains('gemini') || lower.contains('gemma') || lower.startsWith('google/')) {
        return 'google'
    }
    if (lower.contains('kimi') || lower.contains('moonshot')) {
        return 'moonshot'
    }
    if (lower.contains('qwen') || lower.contains('alibaba')) {
        return 'qwen'
    }
    if (lower.contains('nova') || lower.contains('amazon.')) {
        return 'amazon'
    }
    if (lower.contains('mistral') || lower.contains('codestral')) {
        return 'mistral'
    }
    if (lower.contains('llama') || lower.contains('meta.')) {
        return 'meta'
    }
    if (lower.contains('openai') || lower =~ /(^|[\/\.])(gpt-|o[134](-|$))/) {
        return 'openai'
    }
    return 'unknown'
}

// Warn (or abort when --require_cross_family_review is true) if review_model shares a family with any active producer/escalator
def checkCrossFamilyReview() {
    def annModel = (params.annotate_model ?: params.model) as String
    def revModel = (params.review_model ?: params.model) as String
    def escModel = (params.escalate_model ?: annModel) as String
    def esc2Model = (params.escalate_2_model ?: escModel) as String
    def annFam = modelFamily(annModel)
    def revFam = modelFamily(revModel)
    def escFam = modelFamily(escModel)
    def esc2Fam = modelFamily(esc2Model)
    def strict = isTrue(params.require_cross_family_review)
    def rawMaxRev = isTrue(params.revise) ? (params.max_revise as Integer) : 0
    def effectiveMaxRev = isTrue(params.refine) ? Math.min(rawMaxRev, 1) : rawMaxRev
    def multiConfigured = (params.annotate_model || params.review_model || params.escalate_model || (effectiveMaxRev >= 2 && params.escalate_2_model) || strict)
    if (!multiConfigured) {
        return null
    }
    def clashes = []
    if (revFam == 'unknown' || annFam == 'unknown') {
        clashes << "unrecognized model family for review_model (${revModel}, family=${revFam}) or annotate_model (${annModel}, family=${annFam})"
    }
    else if (revFam == annFam) {
        clashes << "review_model (${revModel}, family=${revFam}) shares family with annotate_model (${annModel}, family=${annFam})"
    }
    if (effectiveMaxRev >= 1) {
        if (escFam == 'unknown') {
            clashes << "unrecognized model family for escalate_model (${escModel}, family=${escFam})"
        }
        else if (revFam != 'unknown' && revFam == escFam && (params.escalate_model || strict)) {
            clashes << "review_model (${revModel}, family=${revFam}) shares family with escalate_model (${escModel}, family=${escFam})"
        }
    }
    if (effectiveMaxRev >= 2) {
        if (esc2Fam == 'unknown') {
            clashes << "unrecognized model family for escalate_2_model (${esc2Model}, family=${esc2Fam})"
        }
        else if (revFam != 'unknown' && revFam == esc2Fam && (params.escalate_2_model || strict)) {
            clashes << "review_model (${revModel}, family=${revFam}) shares family with escalate_2_model (${esc2Model}, family=${esc2Fam})"
        }
    }
    if (clashes) {
        def msg = "Cross-family review check: ${clashes.join('; ')}. Same-family self-review misses ~33% of real defects."
        if (strict) {
            error("${msg} Choose an orthogonal --review_model family or set --require_cross_family_review false.")
        }
        log.warn(msg)
    }
}

// The model of an agent stage as conf/base.config routes it: `annotate` (SDRF_ANNOTATE and SDRF_REFINE), `review`
// (SDRF_REVIEW), `revise` (SDRF_REVISE of round 1, after a FAIL or an escalation) and `revise_2` (SDRF_REVISE of
// round 2). The provenance record names it as the model of the stage's entry. tests/functions/stage_config.nf.test
// fails when this and conf/base.config differ.
def stageModel(stage) {
    def annotate = params.annotate_model ?: params.model
    def escalate = params.escalate_model ?: annotate
    def models = [annotate: annotate, review: params.review_model ?: params.model, revise: escalate, revise_2: params.escalate_2_model ?: escalate]
    if (!models.containsKey(stage)) {
        error("Unknown agent stage: ${stage}")
    }
    return models[stage] as String
}

// The thinking effort of an agent stage as conf/base.config sets it (`defaultThinkingLevel`), or null when the
// stage runs at the runtime's default, which the provenance record then leaves out
def stageEffort(stage) {
    def efforts = [annotate: params.annotate_effort, review: params.review_effort, revise: params.escalate_effort, revise_2: params.escalate_2_effort ?: params.escalate_effort]
    if (!efforts.containsKey(stage)) {
        error("Unknown agent stage: ${stage}")
    }
    return efforts[stage] ? efforts[stage] as String : null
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

// Delete <outdir>/<rel>, a provenance record that an earlier run published, when this run publishes the files next
// to it without a record: the old record describes content that is no longer there, and a dataset PR made from
// the folder would carry it. Returns whether a file was deleted; a file that cannot be deleted is logged as an error.
// A record that belongs to one of `inputs` (the samplesheet's ref_sdrf and ref_dir paths; see inputOf) is the user's
// input, not an earlier run's output: it is kept, with a warning.
def retireStaleRecord(outdir, rel, inputs = []) {
    if (!outdir) {
        return false
    }
    def f = file(outdir as String).resolve(rel as String)
    if (!f.exists()) {
        return false
    }
    if (outsideOutdir(outdir, f)) {
        log.warn("Kept ${f}: it resolves to ${f.toRealPath()}, outside the output directory, so this run does not delete it. Check it by hand.")
        return false
    }
    def input = inputOf(f, inputs)
    if (input?.problem) {
        log.warn("Kept ${f}: this run wrote no provenance record for the files next to it, but it cannot tell whether the record belongs to an input of this run: ${input.input} could not be read in full (${input.problem}). It may not describe the files next to it.")
        return false
    }
    if (input) {
        log.warn("Kept ${f}: this run wrote no provenance record for the files next to it, but the record belongs to an input of this run (${input.input}). It may not describe the files next to it.")
        return false
    }
    if (!f.delete()) {
        log.error("Could not delete ${f}: an earlier run published it, and this run wrote no provenance record for the files next to it. Delete it by hand; it does not describe them.")
        return false
    }
    log.warn("Deleted ${f}: an earlier run published it, and this run wrote no provenance record for the files next to it")
    return true
}

// The first of `inputs` (the samplesheet's ref_sdrf and ref_dir paths) that deleting the file or folder `f` would
// delete: an input, a file or link in a ref_dir (the SDRF and the files that review-existing mode reads from it), or
// the published record of a ref_sdrf (publishedRecord), that is `f` or lies in it. Each is compared by its real path,
// so a symbolic link to the output directory or to an input does not hide one, and by its own absolute path, so a
// symbolic link inside `f` that points elsewhere is kept too (deleting `f` would delete the link). A ref_dir that
// cannot be read in full (a folder in it that cannot be listed, a loop of linked folders, or more than `limit`
// entries) counts as a match with a `problem`, so the caller keeps `f`: it cannot tell. Returns [input: <path>, problem: <reason or null>], or null.
def inputOf(f, inputs, limit = 100000) {
    def real = f.toRealPath()
    def lexical = f.toAbsolutePath().normalize()
    def found = null
    (inputs ?: []).find { p ->
        def i = file(p as String)
        def scan = inputEntries(i, limit)
        if (scan.problem) {
            found = [input: p as String, problem: scan.problem]
            return true
        }
        def hit = scan.paths
            .findAll { q -> q && java.nio.file.Files.exists(q, java.nio.file.LinkOption.NOFOLLOW_LINKS) }
            .any { q ->
                q.toAbsolutePath().normalize().startsWith(lexical) || (q.exists() && q.toRealPath().startsWith(real))
            }
        if (hit) {
            found = [input: p as String, problem: null]
        }
        return hit
    }
    return found
}

// The paths inputOf compares for one input `i`: the input itself, and for a ref_dir every entry in it (walked from its
// real path, so a ref_dir that is itself a symbolic link is read too, and each entry also under the path given in the
// samplesheet), or for a ref_sdrf its published record. Linked folders in a ref_dir are walked too, so a link in a
// linked folder counts as well. Only paths are compared, so a file that cannot be opened does not matter. `problem`
// says why the list may be incomplete: a folder that cannot be listed, a loop of linked folders, or more than `limit`
// entries (inputOf then keeps the candidate).
def inputEntries(i, limit = 100000) {
    def paths = [i]
    if (!java.nio.file.Files.isDirectory(i)) {
        if (i.exists()) {
            paths << publishedRecord(i)
        }
        return [paths: paths, problem: null]
    }
    try {
        def root = i.toRealPath()
        def entries = java.nio.file.Files
            .walk(root, java.nio.file.FileVisitOption.FOLLOW_LINKS)
            .withCloseable { w ->
                w.limit(limit + 2).collect(java.util.stream.Collectors.toList())
            }
        // Files.walk lists the ref_dir itself first; it is not one of its entries
        if (entries.size() - 1 > limit) {
            return [paths: paths, problem: "it has more than ${limit} entries"]
        }
        entries.each { q ->
            paths << q
            paths << i.resolve(root.relativize(q).toString())
        }
        return [paths: paths, problem: null]
    }
    catch (e: UncheckedIOException) {
        return [paths: paths, problem: (e.cause ?: e).toString()]
    }
    catch (e: IOException) {
        return [paths: paths, problem: e.toString()]
    }
}

// Whether `f` lies outside the output directory once symbolic links are followed (a PXD folder in it that links
// elsewhere). The retire helpers never delete such a file or folder: this run cannot tell that it published it.
def outsideOutdir(outdir, f) {
    return !f.toRealPath().startsWith(file(outdir as String).toRealPath())
}

// Delete the folder <outdir>/<rel> (a PXD's final/) that an earlier run published, when this run's summary says the
// PXD has no final output (final_output `failed` or `none`): its files would contradict the summary, and a dataset PR
// made from them would carry an SDRF that this run did not pass. Returns whether a folder was deleted; a folder that
// cannot be deleted is logged as an error. A folder that is, or holds, one of `inputs` (the samplesheet's ref_sdrf
// and ref_dir paths, or a ref_sdrf's published record; see inputOf) is the user's input, not an earlier run's output:
// it is kept, with a warning.
def retireStaleFolder(outdir, rel, inputs = []) {
    if (!outdir) {
        return false
    }
    def f = file(outdir as String).resolve(rel as String)
    if (!f.exists()) {
        return false
    }
    if (outsideOutdir(outdir, f)) {
        log.warn("Kept ${f}: it resolves to ${f.toRealPath()}, outside the output directory, so this run does not delete it. Check it by hand.")
        return false
    }
    def input = inputOf(f, inputs)
    if (input?.problem) {
        log.warn("Kept ${f}: this run has no final output for this PXD (see final_output in the summary), but it cannot tell whether the folder holds an input of this run: ${input.input} could not be read in full (${input.problem}). Its files were not passed by this run.")
        return false
    }
    if (input) {
        log.warn("Kept ${f}: this run has no final output for this PXD (see final_output in the summary), but the folder holds an input of this run (${input.input}). Its files were not passed by this run.")
        return false
    }
    if (!f.deleteDir()) {
        log.error("Could not delete ${f}: an earlier run published it, and this run has no final output for this PXD (see final_output in the summary). Delete it by hand; its files were not passed by this run.")
        return false
    }
    log.warn("Deleted ${f}: an earlier run published it, and this run has no final output for this PXD (see final_output in the summary)")
    return true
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
        annotate_model: params.annotate_model ?: params.model,
        review_model: params.review_model ?: params.model,
        escalate_model: params.escalate_model ?: (params.annotate_model ?: params.model),
        escalate_2_model: params.escalate_2_model ?: (params.escalate_model ?: (params.annotate_model ?: params.model)),
        agent_api_provider: agent.apiProvider,
        agent_container: agent.container,
    ]
    return new org.yaml.snakeyaml.Yaml().dumpAsMap(versions)
}
