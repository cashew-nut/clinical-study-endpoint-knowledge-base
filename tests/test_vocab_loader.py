"""The vocab loader and validator, and the shipped vocabularies themselves.

Two kinds of test:

* structural tests that the validator catches a broken vocab file, by mutating
  a good vocabulary and asserting the specific error, and
* content tests that the shipped vocabularies conform a set of reference
  endpoints: PFS, ORR, FEV1 change from baseline, HbA1c change from baseline
  and ACR20.
"""

from __future__ import annotations

import copy
import re

import duckdb
import pytest

from clinical_endpoints.vocab.loader import (
    VocabError,
    default_vocab_dir,
    load_vocab,
    normalise,
    validate_vocab,
    write_vocab_tables,
)
from clinical_endpoints.vocab.schema import DIMENSIONS


@pytest.fixture(scope="module")
def vocab_dir():
    return default_vocab_dir(__file__)


@pytest.fixture(scope="module")
def docs(vocab_dir):
    return load_vocab(vocab_dir)


# ------------------------------------------------------------------ loading


def test_shipped_vocabulary_validates_clean(docs):
    result = validate_vocab(docs)
    assert result.errors == [], "shipped vocabulary has validation errors"


#: shift_from_baseline is `inherit_event_polarity`, so its direction depends
#: on an event's polarity, yet it names no event and so stays outside
#: `event_family`. The validator's warning exists to flag that case, so it is
#: expected on the shipped vocabulary. Every other warning is still caught.
_EXPECTED_SHIPPED_WARNINGS = [
    "forms.yaml: shift_from_baseline: direction_rule 'inherit_event_polarity' "
    "implies an event but `event_family` is not true -- the two properties "
    "can drift apart unnoticed",
]


def test_shipped_vocabulary_has_no_warnings(docs):
    result = validate_vocab(docs)
    assert result.warnings == _EXPECTED_SHIPPED_WARNINGS, "shipped vocabulary has validation warnings"


def test_every_dimension_file_is_present_and_declares_itself(docs):
    for spec in DIMENSIONS:
        assert docs[spec.dimension]["dimension"] == spec.dimension
        assert docs[spec.dimension]["terms"]


def test_missing_file_raises_vocab_error(tmp_path):
    with pytest.raises(VocabError, match="Missing vocab file"):
        load_vocab(tmp_path)


def test_unparseable_file_raises_vocab_error(tmp_path, vocab_dir):
    for spec in DIMENSIONS:
        (tmp_path / spec.filename).write_text((vocab_dir / spec.filename).read_text())
    (tmp_path / "ta_mesh_mapping.yaml").write_text("terms: [")
    with pytest.raises(VocabError, match="not valid YAML"):
        load_vocab(tmp_path)


# --------------------------------------------------------------- validation


def test_duplicate_term_id_is_an_error(docs):
    broken = copy.deepcopy(docs)
    broken["form"]["terms"].append(dict(broken["form"]["terms"][0]))
    assert any("duplicate term id" in e for e in validate_vocab(broken).errors)


def test_synonym_claimed_by_two_terms_is_an_error(docs):
    broken = copy.deepcopy(docs)
    terms = broken["measurement"]["terms"]
    terms[1].setdefault("synonyms", []).append(terms[0]["synonyms"][0])
    assert any("claimed by both" in e for e in validate_vocab(broken).errors)


def test_uncompilable_regex_is_an_error(docs):
    broken = copy.deepcopy(docs)
    broken["form"]["terms"][0].setdefault("patterns", []).append("([unclosed")
    assert any("does not compile" in e for e in validate_vocab(broken).errors)


def test_dangling_cross_file_reference_is_an_error(docs):
    broken = copy.deepcopy(docs)
    broken["measurement"]["terms"][0]["default_scale"] = "furlongs"
    assert any("is not a scale id" in e for e in validate_vocab(broken).errors)


def test_precedence_list_out_of_step_with_terms_is_an_error(docs):
    broken = copy.deepcopy(docs)
    broken["form"]["match_precedence"].remove("time_to_event")
    assert any("omits" in e and "time_to_event" in e for e in validate_vocab(broken).errors)


def test_derivation_needs_a_known_kind_span_and_a_complete_precedence(docs):
    broken = copy.deepcopy(docs)
    broken["derivation"]["terms"][0]["kind"] = "vibes"
    broken["derivation"]["terms"][1]["span"] = "forever"
    broken["derivation"]["match_precedence"].remove("nadir")
    errors = validate_vocab(broken).errors
    assert any("derivations.yaml" in e and "kind 'vibes'" in e for e in errors)
    assert any("derivations.yaml" in e and "span 'forever'" in e for e in errors)
    assert any("derivations.yaml" in e and "omits" in e and "nadir" in e for e in errors)


def test_unknown_direction_rule_is_an_error(docs):
    broken = copy.deepcopy(docs)
    broken["form"]["terms"][0]["direction_rule"] = "vibes"
    assert any("direction_rule" in e for e in validate_vocab(broken).errors)


def test_undeclared_concept_is_an_error(docs):
    broken = copy.deepcopy(docs)
    broken["measurement"]["terms"][0]["concept"] = "brand_new_concept"
    errors = validate_vocab(broken).errors
    assert any("used but not declared" in e for e in errors)


def test_measurement_must_not_auto_conform_when_unmatched(docs):
    broken = copy.deepcopy(docs)
    broken["measurement"]["on_unmatched"] = "not_stated"
    assert any("must never auto-conform" in e for e in validate_vocab(broken).errors)


def test_tied_therapeutic_area_precedence_is_an_error(docs):
    broken = copy.deepcopy(docs)
    broken["therapeutic_area"]["terms"][1]["precedence"] = broken["therapeutic_area"]["terms"][0]["precedence"]
    assert any("must be unique" in e for e in validate_vocab(broken).errors)


def test_tied_timepoint_priority_is_an_error(docs):
    broken = copy.deepcopy(docs)
    broken["timepoint_pattern"]["terms"][1]["priority"] = broken["timepoint_pattern"]["terms"][0]["priority"]
    assert any("must be unique" in e for e in validate_vocab(broken).errors)


def test_ta_mesh_mapping_to_unknown_area_is_an_error(docs):
    broken = copy.deepcopy(docs)
    broken["ta_mesh_mapping"]["term_overrides"]["Asthma"] = "pulmonology"
    assert any("unknown therapeutic area" in e for e in validate_vocab(broken).errors)


# ---------------------------------------------------------- event semantics


def test_event_duplicate_term_id_is_an_error(docs):
    broken = copy.deepcopy(docs)
    broken["event"]["terms"].append(dict(broken["event"]["terms"][0]))
    assert any("duplicate term id" in e for e in validate_vocab(broken).errors)


def test_event_synonym_claimed_by_two_events_is_an_error(docs):
    broken = copy.deepcopy(docs)
    terms = [t for t in broken["event"]["terms"] if t.get("synonyms")]
    terms[1].setdefault("synonyms", []).append(terms[0]["synonyms"][0])
    assert any("claimed by both" in e for e in validate_vocab(broken).errors)


def test_event_polarity_outside_closed_set_is_an_error(docs):
    broken = copy.deepcopy(docs)
    broken["event"]["terms"][0]["polarity"] = "vibes"
    assert any("polarity" in e and "vibes" in e for e in validate_vocab(broken).errors)


def test_event_ascertained_by_naming_unknown_measurement_is_an_error(docs):
    broken = copy.deepcopy(docs)
    broken["event"]["terms"][0]["ascertained_by"] = ["not_a_real_measurement"]
    assert any("not a measurement id" in e for e in validate_vocab(broken).errors)


def test_event_components_naming_unknown_event_is_an_error(docs):
    broken = copy.deepcopy(docs)
    union = next(t for t in broken["event"]["terms"] if t.get("components"))
    union["components"] = ["not_a_real_event"]
    assert any("not a event id" in e or "not an event id" in e for e in validate_vocab(broken).errors)


def test_event_components_cycle_is_an_error(docs):
    broken = copy.deepcopy(docs)
    broken["event"]["terms"].append({"id": "cycle_a", "label": "Cycle A", "components": ["cycle_b"]})
    broken["event"]["terms"].append({"id": "cycle_b", "label": "Cycle B", "components": ["cycle_a"]})
    assert any("forms a cycle" in e for e in validate_vocab(broken).errors)


def test_event_components_with_synonyms_is_an_error(docs):
    broken = copy.deepcopy(docs)
    union = next(t for t in broken["event"]["terms"] if t.get("components"))
    union["synonyms"] = ["should not coexist with components"]
    assert any("both `components` and synonyms/patterns" in e for e in validate_vocab(broken).errors)


def test_measurement_implies_event_naming_unknown_event_is_an_error(docs):
    broken = copy.deepcopy(docs)
    broken["measurement"]["terms"][0]["implies_event"] = "not_a_real_event"
    assert any("implies_event" in e and "not a event id" in e for e in validate_vocab(broken).errors)


def test_named_endpoint_missing_form_is_an_error(docs):
    broken = copy.deepcopy(docs)
    del broken["named_endpoints"]["definitions"][0]["form"]
    assert any("missing `form`" in e for e in validate_vocab(broken).errors)


def test_named_endpoint_form_naming_unknown_form_is_an_error(docs):
    broken = copy.deepcopy(docs)
    broken["named_endpoints"]["definitions"][0]["form"] = "not_a_real_form"
    assert any(".form = " in e and "is not a form id" in e for e in validate_vocab(broken).errors)


def test_named_endpoint_event_naming_unknown_event_is_an_error(docs):
    broken = copy.deepcopy(docs)
    broken["named_endpoints"]["definitions"][0]["event"] = "not_a_real_event"
    assert any(".event = " in e and "is not an event id" in e for e in validate_vocab(broken).errors)


def test_named_endpoint_reference_naming_unknown_reference_is_an_error(docs):
    broken = copy.deepcopy(docs)
    broken["named_endpoints"]["definitions"][0]["reference"] = "not_a_real_reference"
    assert any(".reference = " in e and "is not a reference id" in e for e in validate_vocab(broken).errors)


def test_named_endpoint_default_measurement_naming_unknown_measurement_is_an_error(docs):
    broken = copy.deepcopy(docs)
    broken["named_endpoints"]["definitions"][0]["default_measurement"] = "not_a_real_measurement"
    assert any(".default_measurement = " in e and "is not a measurement id" in e for e in validate_vocab(broken).errors)


def test_named_endpoint_synonym_claimed_by_two_definitions_is_an_error(docs):
    broken = copy.deepcopy(docs)
    definitions = broken["named_endpoints"]["definitions"]
    definitions[1].setdefault("synonyms", []).append(definitions[0]["synonyms"][0])
    assert any("claimed by both" in e for e in validate_vocab(broken).errors)


def test_named_endpoint_tte_definition_with_reference_needs_a_citation(docs):
    broken = copy.deepcopy(docs)
    pfs = next(d for d in broken["named_endpoints"]["definitions"] if d["id"] == "pfs")
    pfs.pop("citation", None)
    assert any("no `citation`" in e for e in validate_vocab(broken).errors)


def test_synonym_claimed_by_both_measurement_and_event_is_an_error(docs):
    """The ambiguous-synonym rule extends across measurement, event and
    named_endpoint."""
    broken = copy.deepcopy(docs)
    measurement_term = next(t for t in broken["measurement"]["terms"] if t.get("synonyms"))
    event_term = next(t for t in broken["event"]["terms"] if t.get("synonyms"))
    event_term["synonyms"].append(measurement_term["synonyms"][0])
    errors = validate_vocab(broken).errors
    assert any("claimed by both measurement" in e and "event" in e for e in errors)


def test_synonym_claimed_by_both_named_endpoint_and_measurement_is_an_error(docs):
    broken = copy.deepcopy(docs)
    measurement_term = next(t for t in broken["measurement"]["terms"] if t.get("synonyms"))
    broken["named_endpoints"]["definitions"][0]["synonyms"].append(measurement_term["synonyms"][0])
    errors = validate_vocab(broken).errors
    assert any("named_endpoint" in e and "measurement" in e for e in errors)


def test_form_event_family_must_be_boolean(docs):
    broken = copy.deepcopy(docs)
    broken["form"]["terms"][0]["event_family"] = "yes please"
    assert any("event_family must be a boolean" in e for e in validate_vocab(broken).errors)


def test_form_direction_rule_implying_event_without_event_family_warns(docs):
    broken = copy.deepcopy(docs)
    change_from_baseline = next(t for t in broken["form"]["terms"] if t["id"] == "change_from_baseline")
    change_from_baseline["direction_rule"] = "inherit_event_polarity"
    assert any(
        "implies an event but `event_family` is not true" in w for w in validate_vocab(broken).warnings
    )


# ------------------------------------------------------- the matching contract


def test_matching_contract_validates_clean(docs):
    assert "matching" in docs
    assert validate_vocab(docs).errors == []


def test_substring_synonym_matching_is_rejected(docs):
    broken = copy.deepcopy(docs)
    broken["matching"]["synonyms"]["match"] = "substring"
    assert any("whole_token" in e for e in validate_vocab(broken).errors)


def test_cascade_must_end_in_a_fallback(docs):
    broken = copy.deepcopy(docs)
    broken["matching"]["cascade"]["form"] = [{"field": "measure", "match_method": "exact"}]
    assert any("must end in a `fallback`" in e for e in validate_vocab(broken).errors)


def test_cascade_field_must_exist_on_the_outcome_row(docs):
    broken = copy.deepcopy(docs)
    broken["matching"]["cascade"]["form"][0]["field"] = "sponsor"
    assert any("unknown field" in e for e in validate_vocab(broken).errors)


def test_inferred_matches_rank_below_exact_ones(docs):
    broken = copy.deepcopy(docs)
    broken["matching"]["provenance"]["confidence_floor"]["syntactic_rule"] = 1.0
    assert any("rank exact above syntactic_rule" in e for e in validate_vocab(broken).errors)


# The defect this contract exists to prevent. Each string below contains a short
# acronym synonym as a SUBSTRING of an unrelated word; matching synonyms without
# token boundaries assigned 9.8% of all outcome rows to `epistaxis_severity_score`
# via `ess` inside "assessment" and "progression", and similar for the rest.
SUBSTRING_TRAPS = [
    ("Quality of life assessment", "ess", "epistaxis_severity_score"),
    ("Disease progression", "ess", "epistaxis_severity_score"),
    ("Health-Related Quality of Life", "alt", "liver_enzymes"),
    ("Fatigue", "fa", "fluorescein_angiography_findings"),
    ("Number of participants with preeclampsia", "ree", "resting_metabolic_rate"),
]


@pytest.mark.parametrize("text,acronym,must_not_match", SUBSTRING_TRAPS)
def test_short_acronyms_do_not_match_inside_longer_words(docs, text, acronym, must_not_match):
    term = next(t for t in docs["measurement"]["terms"] if t["id"] == must_not_match)
    assert acronym.upper() in [s.upper() for s in term["synonyms"]], (
        f"fixture assumes {must_not_match} lists {acronym!r}; update the fixture if that changed"
    )
    matcher = _matcher(docs["measurement"], order_key="_none")
    assert _match(matcher, normalise(text)) != must_not_match


def test_longest_match_prefers_the_specific_term(docs):
    """measurements.yaml declares no precedence, so specificity comes from span."""
    matcher = _matcher(docs["measurement"], order_key="_none")
    cases = [
        ("Number of Participants With AEs Leading to Discontinuation of Study Intervention",
         "adverse_event_leading_to_discontinuation"),
        ("Change from Baseline in the Impact of Weight on Quality of Life-Lite (IWQOL-Lite-CT)",
         "iwqol_lite"),
    ]
    for text, expected in cases:
        assert _match_longest(matcher, normalise(text)) == expected


# -------------------------------------------------------------- persistence


def test_write_vocab_tables_is_idempotent(docs, vocab_dir):
    con = duckdb.connect(":memory:")
    first = write_vocab_tables(con, docs, vocab_dir=vocab_dir)
    second = write_vocab_tables(con, docs, vocab_dir=vocab_dir)
    # Term tables are replaced wholesale; only the load log accumulates.
    assert {k: v for k, v in first.items() if k != "_load_log"} == {
        k: v for k, v in second.items() if k != "_load_log"
    }
    assert con.execute("SELECT count(*) FROM vocab._load_log").fetchone()[0] == 2 * first["_load_log"]


def test_written_tables_are_queryable(docs, vocab_dir):
    con = duckdb.connect(":memory:")
    write_vocab_tables(con, docs, vocab_dir=vocab_dir)
    assert con.execute("SELECT count(*) FROM vocab.forms").fetchone()[0] == len(docs["form"]["terms"])
    assert con.execute(
        "SELECT direction_rule FROM vocab.forms WHERE id = 'responder_proportion'"
    ).fetchone()[0] == "higher_count_better"
    assert con.execute(
        "SELECT ta_id FROM vocab.ta_mesh_term_overrides WHERE mesh_term_normalised = ?",
        [normalise("Carcinoma, Non-Small-Cell Lung")],
    ).fetchone()[0] == "oncology"


def test_every_synonym_lands_in_the_synonyms_table(docs, vocab_dir):
    con = duckdb.connect(":memory:")
    write_vocab_tables(con, docs, vocab_dir=vocab_dir)
    expected = sum(
        len(term.get("synonyms") or [])
        for spec in DIMENSIONS
        for term in docs[spec.dimension]["terms"]
    )
    # named_endpoints.yaml is not a DimensionSpec (see its own header), but its
    # synonyms land in this same shared table, tagged dimension='named_endpoint'.
    expected += sum(len(e.get("synonyms") or []) for e in docs["named_endpoints"]["definitions"])
    assert con.execute("SELECT count(*) FROM vocab.synonyms").fetchone()[0] == expected


# ----------------------------------------------- the vocabularies themselves


def _matcher(doc, order_key="match_precedence", terms_key="terms"):
    by_id = {t["id"]: t for t in doc[terms_key]}
    order = doc.get(order_key) or list(by_id)
    compiled = []
    for term_id in order:
        term = by_id[term_id]
        compiled.append((
            term_id,
            [re.compile(p, re.I) for p in term.get("patterns") or []],
            [
                re.compile(r"(?<![a-z0-9])" + re.escape(s.lower()) + r"(?![a-z0-9])")
                for s in term.get("synonyms") or []
            ],
        ))
    return compiled


def _match_measurement_with_named_endpoint_fallback(docs, normalised):
    """Simulates the first two steps of `conform_row`: a direct measurement
    match wins, and failing that a named-endpoint hit's `default_measurement`
    is used. This is how PFS, OS and TTR resolve, since their endpoint-name
    synonyms live in named_endpoints.yaml rather than measurements.yaml."""
    measurements = _matcher(docs["measurement"], order_key="_none")
    direct = _match(measurements, normalised)
    if direct:
        return direct
    named_endpoints = _matcher(docs["named_endpoints"], order_key="_none", terms_key="definitions")
    hit = _match_longest(named_endpoints, normalised)
    if hit:
        by_id = {e["id"]: e for e in docs["named_endpoints"]["definitions"]}
        return by_id[hit].get("default_measurement")
    return None


def _match(compiled, text):
    for term_id, patterns, synonyms in compiled:
        if any(p.search(text) for p in patterns) or any(s.search(text) for s in synonyms):
            return term_id
    return None


def _match_longest(compiled, text):
    """matching.yaml's `strategy_when_unordered: longest_match_wins`. The span
    is taken across all of a term's synonyms and patterns, not the first
    that hits."""
    best_span, best_id = 0, None
    for term_id, patterns, synonyms in compiled:
        for expression in (*patterns, *synonyms):
            found = expression.search(text)
            if found and found.end() - found.start() > best_span:
                best_span, best_id = found.end() - found.start(), term_id
    return best_id


def _derive_direction(docs, form_id, measurement_id, text):
    forms = {t["id"]: t for t in docs["form"]["terms"]}
    measurements = {t["id"]: t for t in docs["measurement"]["terms"]}
    form = forms[form_id or docs["form"]["default_when_unmatched"]]
    measurement = measurements.get(measurement_id, {})

    cues = docs["direction"]["event_polarity_cues"]
    polarity = measurement.get("event_polarity")
    for candidate in ("benefit", "harm"):
        if any(re.search(p, text, re.I) for p in cues[candidate]):
            polarity = candidate
            break

    rule = form["direction_rule"]
    if rule == "higher_count_better":
        return "increase_is_better"
    if rule == "neutral":
        return "neutral"
    if rule == "inherit_event_polarity":
        return {"harm": "decrease_is_better", "benefit": "increase_is_better"}.get(
            polarity, docs["direction"]["default_when_underivable"]
        )
    if rule == "time_polarity":
        return {"harm": "longer_is_better", "benefit": "shorter_is_better"}.get(
            polarity, docs["direction"]["default_when_underivable"]
        )
    return measurement.get("default_direction", docs["direction"]["default_when_underivable"])


# (measure text, expected form, expected measurement, expected direction)
REFERENCE_TABLE_FIXTURES = [
    ("Progression-Free Survival (PFS)", "time_to_event", "tumour_burden_recist", "longer_is_better"),
    ("Overall Survival (OS)", "time_to_event", "vital_status", "longer_is_better"),
    ("Objective Response Rate (ORR)", "responder_proportion", "tumour_burden_recist", "increase_is_better"),
    ("Change from Baseline in FEV1 at Week 12", "change_from_baseline", "fev1", "increase_is_better"),
    ("Change from baseline in Hemoglobin A1c (HbA1c)", "change_from_baseline", "hba1c", "decrease_is_better"),
    ("Proportion of participants achieving ACR20 response at Week 24",
     "responder_proportion", "acr_response_composite", "increase_is_better"),
    # Direction traps: same form, opposite answers.
    ("Number of Participants With Treatment Emergent Adverse Events (TEAEs)",
     "incidence_proportion", "adverse_event", "decrease_is_better"),
    ("30-day mortality", "incidence_proportion", "vital_status", "decrease_is_better"),
    ("2-Year Overall Survival (OS)", "event_free_rate_at_timepoint", "vital_status", "increase_is_better"),
    ("Time to Response (TTR)", "time_to_event", "tumour_burden_recist", "shorter_is_better"),
    ("Time to initiation of rescue medication over 40 weeks",
     "time_to_event", "rescue_medication_use", "longer_is_better"),
    # A bare instrument name conforms with form=not_stated, not as a failure.
    ("Psoriasis Area and Severity Index (PASI)", "not_stated", "pasi", "decrease_is_better"),
    ("Percent change in body weight from Baseline",
     "percent_change_from_baseline", "body_weight", "decrease_is_better"),
    ("Maximum Observed Plasma Concentration (Cmax) of Mitapivat",
     "value_at_timepoint", "pk_cmax", "neutral"),
    ("Safety and Tolerability", "descriptive", "adverse_event", "neutral"),
]


@pytest.mark.parametrize("text,form_id,measurement_id,direction_id", REFERENCE_TABLE_FIXTURES)
def test_reference_table_fixtures_conform(docs, text, form_id, measurement_id, direction_id):
    normalised = normalise(text)
    forms = _matcher(docs["form"])
    got_form = _match(forms, normalised) or docs["form"]["default_when_unmatched"]
    got_measurement = _match_measurement_with_named_endpoint_fallback(docs, normalised)
    got_direction = _derive_direction(docs, got_form, got_measurement, normalised)
    assert (got_form, got_measurement, got_direction) == (form_id, measurement_id, direction_id)


TIMEPOINT_FIXTURES = [
    ("Event-driven, trial is estimated to be up to 4.5 years", "event_driven"),
    ("Baseline, Week 24", "baseline_to_timepoint"),
    # The connective does not carry the change/cumulative distinction, the
    # form does. Of 21 rows whose time_frame is "baseline ... through ...
    # <horizon>", 9 pair with a change-family form and 8 with a cumulative
    # one; for "up to" it is 19 to 5. See timepoint_patterns.yaml's
    # connective_evidence and its `disambiguation` block.
    ("Baseline through Week 52", "baseline_to_timepoint"),
    ("Baseline up to Week 24", "baseline_to_timepoint"),
    ("Through Week 24", "cumulative_window"),
    ("Week 24", "single_fixed"),
    ("7 months", "bare_duration"),
    ("Weeks 28, 36, and 48", "multi_timepoint"),
    ("5 days following randomization", "anchored_offset"),
    ("90 ± 7 days", "visit_window"),
    ("Periprocedural", "event_relative"),
    ("Baseline", "baseline_only"),
    # Round two additions, one per preprocessing step or pattern the wider sample
    # forced. Each of these classified as `unspecified` before round two.
    ("Week 0 (Visit 1) to Week 52 (Visit 9)", "baseline_to_timepoint"),
    ("Week-0, week-12, and week-24", "multi_timepoint"),
    ("12th week", "single_fixed"),
    ("60 minutes", "bare_duration"),
    ("36 months from enrollment", "anchored_offset"),
    ("6 months after diagnosis of TA-TMA", "anchored_offset"),
    ("week 24 to week 48", "cumulative_window"),
    ("Day of Surgery", "event_relative"),
]


_UNITS = r"(?:minute|hour|day|week|month|year|visit|cycle)"


def _drop_uninformative_parentheticals(text):
    """timepoint_patterns.yaml preprocessing: drop a "(...)" group only when a
    digit+unit still survives outside it, so "Week 0 (Visit 1) to Week 52 (Visit
    9)" collapses but "Baseline (Week 0) to (Week 76)" is left intact."""
    while True:
        match = re.search(r"\s*\([^()]*\)", text)
        if not match:
            return text
        without = f"{text[:match.start()]} {text[match.end():]}"
        if not re.search(rf"\d+\s*{_UNITS}|{_UNITS}\s*\d+", without, re.I):
            return text
        text = re.sub(r"\s+", " ", without).strip()


def _classify_timepoint(docs, text):
    doc = docs["timepoint_pattern"]
    prepared = normalise(text)
    prepared = _drop_uninformative_parentheticals(prepared)
    prepared = re.sub(rf"\b({_UNITS})-\s*(\d)", r"\1 \2", prepared, flags=re.I)
    prepared = re.sub(rf"(\d)\s*-\s*({_UNITS}s?)\b", r"\1 \2", prepared, flags=re.I)
    prepared = re.sub(
        rf"(\d+)(?:st|nd|rd|th)\s+({_UNITS})\b", r"\2 \1", prepared, flags=re.I
    )
    prepared = re.sub(r"(\d)(?:st|nd|rd|th)\b", r"\1", prepared, flags=re.I)
    prepared = prepared.replace("+/-", "±").rstrip(".;")
    for word, value in doc["numeral_words"].items():
        prepared = re.sub(rf"\b{re.escape(word)}\b", str(value), prepared)
    for abbreviation, full in doc["abbreviations"].items():
        prepared = re.sub(rf"\b{re.escape(abbreviation)}\b", full, prepared)

    for term in sorted(doc["terms"], key=lambda t: t["priority"]):
        if any(re.search(g, prepared, re.I) for g in term.get("not_if_matches") or []):
            continue
        if any(re.search(p, prepared, re.I) for p in term.get("patterns") or []):
            return term["id"]
    return "unspecified"


@pytest.mark.parametrize("text,expected", TIMEPOINT_FIXTURES)
def test_timepoint_fixtures_classify(docs, text, expected):
    assert _classify_timepoint(docs, text) == expected


def test_bare_duration_is_not_read_as_a_fixed_timepoint(docs):
    """"6 weeks" is an observation period; "Week 6" is an assessment visit."""
    assert _classify_timepoint(docs, "6 weeks") == "bare_duration"
    assert _classify_timepoint(docs, "Week 6") == "single_fixed"


# ----------------------------------------------------- projection integrity


def _template_for(doc: dict, form_id: str) -> dict:
    return next(t for t in doc["usdm_templates"]["templates"] if t["form"] == form_id)


def test_timepoint_pattern_missing_role_is_an_error(docs):
    broken = copy.deepcopy(docs)
    del broken["timepoint_pattern"]["terms"][0]["role"]
    assert any("role" in e and "None" in e for e in validate_vocab(broken).errors)


def test_timepoint_pattern_role_outside_closed_set_is_an_error(docs):
    broken = copy.deepcopy(docs)
    broken["timepoint_pattern"]["terms"][0]["role"] = "vibes"
    assert any("role 'vibes'" in e for e in validate_vocab(broken).errors)


def test_reference_fallback_on_a_template_with_no_reference_tag_is_an_error(docs):
    """change_from_baseline is reference_entailed and carries a fallback in
    the shipped vocabulary. Strip {reference} from its template and the
    fallback has nothing left to fill."""
    broken = copy.deepcopy(docs)
    entry = _template_for(broken, "change_from_baseline")
    assert entry.get("reference_fallback")
    entry["template"] = "Change in {measurement}[ {timepoint}][ ({scale})]"
    errors = validate_vocab(broken).errors
    assert any("does not render" in e and "change_from_baseline" in e for e in errors)


def test_reference_fallback_on_a_form_outside_the_change_family_is_an_error(docs):
    """value_at_timepoint is not reference_entailed, so a fallback there is
    corpus convention rather than something the form's meaning supplies."""
    broken = copy.deepcopy(docs)
    entry = _template_for(broken, "value_at_timepoint")
    entry["template"] = "{measurement}[ {reference}][ {timepoint}][ ({scale})]"
    entry["reference_fallback"] = "patient_baseline"
    errors = validate_vocab(broken).errors
    assert any("reference_entailed" in e and "value_at_timepoint" in e for e in errors)


def test_reference_fallback_on_time_to_event_is_an_error(docs):
    """time_to_event entails some time origin, not any particular one, so a
    form-keyed fallback gets duration-of-response rows wrong. It is not
    reference_entailed, so this falls out of the general rule."""
    broken = copy.deepcopy(docs)
    entry = _template_for(broken, "time_to_event")
    entry["reference_fallback"] = "randomisation"
    errors = validate_vocab(broken).errors
    assert any("reference_entailed" in e and "time_to_event" in e for e in errors)


def test_shipped_reference_fallbacks_are_all_definitional(docs):
    """Every fallback the shipped file carries sits on a reference_entailed
    form whose template renders {reference}."""
    entailed = {t["id"] for t in docs["form"]["terms"] if t.get("reference_entailed")}
    fallback_forms = {
        t["form"] for t in docs["usdm_templates"]["templates"] if t.get("reference_fallback")
    }
    assert fallback_forms
    assert fallback_forms <= entailed


def test_default_vocab_dir_falls_back_to_the_package_copy(tmp_path, monkeypatch):
    """From a directory with no vocab/ above it, the vocabulary still resolves:
    to the source checkout's vocab/ here, and to the copy force-included as
    clinical_endpoints/_vocab when the package is installed as a wheel."""
    from clinical_endpoints.vocab.loader import default_vocab_dir

    monkeypatch.chdir(tmp_path)
    found = default_vocab_dir()
    assert (found / "measurements.yaml").is_file()
