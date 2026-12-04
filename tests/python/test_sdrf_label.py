import json

import sdrf_label

HEAD = "source name\tcomment[label]\tcomment[modification parameters]\tcomment[data file]\n"
LF = "NT=label free sample;AC=MS:1002038"
TMT = "NT=TMT126;AC=MS:1002616"
TMT_MOD = "NT=TMT6plex;AC=UNIMOD:737;TA=K;MT=Fixed"
CARB = "NT=Carbamidomethyl;AC=UNIMOD:4;TA=C;MT=Fixed"


def sdrf(tmp_path, rows):
    p = tmp_path / "PXD1.sdrf.tsv"
    p.write_text(HEAD + "".join("\t".join(r) + "\n" for r in rows))
    return p


def record(tmp_path, **fields):
    p = tmp_path / "pride.json"
    p.write_text(json.dumps(fields))
    return p


def test_label_free_with_a_tmt_modification_is_a_problem(tmp_path):
    kinds = [k for k, _ in sdrf_label.problems(sdrf(tmp_path, [("s1", LF, TMT_MOD, "a.raw")]))]
    assert kinds == ["modification"]


def test_label_free_with_ordinary_modifications_is_clean(tmp_path):
    assert sdrf_label.problems(sdrf(tmp_path, [("s1", LF, CARB, "a.raw")])) == []


def test_dimethylation_is_a_ptm_not_a_label(tmp_path):
    p = sdrf(tmp_path, [("s1", LF, "NT=Dimethyl;AC=UNIMOD:36;TA=K;MT=Variable", "a.raw")])
    assert sdrf_label.problems(p) == []


def test_matching_label_and_modification_is_clean(tmp_path):
    assert sdrf_label.problems(sdrf(tmp_path, [("s1", TMT, TMT_MOD, "a.raw")])) == []


def test_generic_isotope_labelling_is_not_label_free(tmp_path):
    p = sdrf(tmp_path, [("s1", "NT=isotope labeling;AC=PRIDE:0000310", TMT_MOD, "a.raw")])
    assert sdrf_label.problems(p) == []


def test_label_free_against_a_tmt_record_is_a_problem(tmp_path):
    rec = record(tmp_path, quantificationMethods=[{"name": "TMT"}])
    found = sdrf_label.problems(sdrf(tmp_path, [("s1", LF, CARB, "a.raw")]), rec)
    assert [k for k, _ in found] == ["record"] and "TMT" in found[0][1]


def test_record_without_a_labelling_class_is_clean(tmp_path):
    rec = record(tmp_path, quantificationMethods=[{"name": "Spectral counting"}])
    assert sdrf_label.problems(sdrf(tmp_path, [("s1", LF, CARB, "a.raw")]), rec) == []


def test_record_classes_come_from_the_structured_fields_only(tmp_path):
    rec = record(tmp_path, sampleProcessingProtocol="TMT was not used", quantificationMethods=[])
    assert sdrf_label.problems(sdrf(tmp_path, [("s1", LF, CARB, "a.raw")]), rec) == []


def test_unreadable_record_is_ignored(tmp_path):
    bad = tmp_path / "pride.json"
    bad.write_text("{not json")
    assert sdrf_label.problems(sdrf(tmp_path, [("s1", LF, CARB, "a.raw")]), bad) == []


def test_search_parameter_file_with_isobaric_labels_is_a_problem(tmp_path):
    xml = ("<MaxQuantParams><parameterGroups><parameterGroup><multiplicity>1</multiplicity>"
           "<isobaricLabels><string>TMT6plex-Lys126</string></isobaricLabels></parameterGroup>"
           "</parameterGroups></MaxQuantParams>")
    assert sdrf_label.mqpar_classes(xml.encode()) == {"tmt"}
    p = sdrf(tmp_path, [("s1", LF, CARB, "a.raw")])
    assert [k for k, _ in sdrf_label.problems(p, params={"tmt"})] == ["params"]


def test_search_parameter_file_without_labels_gives_no_class():
    xml = ("<MaxQuantParams><parameterGroups><parameterGroup><multiplicity>1</multiplicity>"
           "<isobaricLabels/></parameterGroup></parameterGroups></MaxQuantParams>")
    assert sdrf_label.mqpar_classes(xml.encode()) == set()


def test_silac_multiplicity_gives_the_silac_class():
    xml = ("<MaxQuantParams><parameterGroups><parameterGroup><multiplicity>2</multiplicity>"
           "<labels><string></string><string>Arg10;Lys8</string></labels></parameterGroup>"
           "</parameterGroups></MaxQuantParams>")
    assert sdrf_label.mqpar_classes(xml.encode()) == {"silac"}


def test_section_names_the_evidence_and_how_to_fix(tmp_path):
    text = sdrf_label.section(sdrf(tmp_path, [("s1", LF, TMT_MOD, "a.raw")]))
    assert "BLOCKER" in text and "one row per channel" in text and "TMT" in text


def test_section_is_short_and_clean_when_nothing_is_wrong(tmp_path):
    text = sdrf_label.section(sdrf(tmp_path, [("s1", TMT, TMT_MOD, "a.raw")]))
    assert "BLOCKER" not in text and "consistent" in text


def test_a_file_without_a_label_column_is_not_checked(tmp_path):
    p = tmp_path / "PXD1.sdrf.tsv"
    p.write_text("source name\tcomment[data file]\ns1\ta.raw\n")
    assert sdrf_label.problems(p) == []


def test_params_are_read_from_the_urls_of_the_files_listing(tmp_path):
    listing = tmp_path / "files.json"
    listing.write_text(json.dumps({"urls": {"x/mqpar.xml": "ftp://h/x/mqpar.xml", "x/other.txt": "ftp://h/other.txt"}}))
    xml = (b"<MaxQuantParams><parameterGroups><parameterGroup><multiplicity>1</multiplicity>"
           b"<isobaricLabels><string>iTRAQ4plex-Lys114</string></isobaricLabels></parameterGroup></parameterGroups></MaxQuantParams>")
    seen = []
    assert sdrf_label.params_classes(listing, fetch=lambda url: seen.append(url) or xml) == {"itraq"}
    assert seen == ["ftp://h/x/mqpar.xml"]


def test_an_unreachable_parameter_file_states_nothing(tmp_path):
    listing = tmp_path / "files.json"
    listing.write_text(json.dumps({"urls": {"mqpar.xml": "ftp://h/mqpar.xml"}}))

    def boom(url):
        raise OSError("no route")
    assert sdrf_label.params_classes(listing, fetch=boom) == set()


def test_a_parameter_file_over_the_size_limit_is_not_parsed(tmp_path):
    listing = tmp_path / "files.json"
    listing.write_text(json.dumps({"urls": {"mqpar.xml": "ftp://h/mqpar.xml"}}))
    assert sdrf_label.params_classes(listing, fetch=lambda url: b"x" * (sdrf_label.MAX_PARAM_BYTES + 1)) == set()


def test_missing_files_listing_gives_no_classes(tmp_path):
    assert sdrf_label.params_classes(tmp_path / "none.json") == set()
