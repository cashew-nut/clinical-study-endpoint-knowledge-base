"""Oncology qualifiers and vocabulary (docs/ONCOLOGY_QUALIFIERS.md): response
criteria and assessor on conformed endpoints, the PFS2/MFS/iDFS names, the
spelled-out RECIST name, biomarkers, treatment settings and the KRAS G12C
drug class."""
from __future__ import annotations

import duckdb
import pytest

from clinical_endpoints.conform.pipeline import ConformedEndpoint, conform_row
from clinical_endpoints.conform.rules import load_rules
from clinical_endpoints.vocab.loader import default_vocab_dir, load_vocab, write_vocab_tables

# KEYNOTE-024's registered primary outcome, as ClinicalTrials.gov words it.
KN024_TITLE = "Progression Free Survival (PFS) Rate at Month 6"
KN024_DESCRIPTION = (
    "PFS was defined as the time from randomization to documented disease progression per Response Evaluation "
    "Criteria in Solid Tumors version 1.1 (RECIST 1.1) or death due to any cause, whichever occurred first and "
    "was based on blinded independent central radiologists' (BICR) review."
)


@pytest.fixture(scope="module")
def vocab_con():
    con = duckdb.connect(":memory:")
    vocab_dir = default_vocab_dir()
    write_vocab_tables(con, load_vocab(vocab_dir), vocab_dir=vocab_dir)
    yield con
    con.close()


@pytest.fixture(scope="module")
def rules(vocab_con):
    return load_rules(vocab_con)


def _conform(rules, measure, description=None) -> ConformedEndpoint:
    r = conform_row(rules, dict(nct_id="NCT00000000", outcome_type="PRIMARY", measure=measure,
                                description=description, time_frame=None, population=None),
                    ta_id="oncology", allocation="RANDOMIZED")
    assert isinstance(r, ConformedEndpoint), r
    return r


def test_keynote_024_primary_conforms_with_criteria_and_assessor(rules):
    r = _conform(rules, KN024_TITLE, KN024_DESCRIPTION)
    assert (r.named_endpoint_id, r.measurement_id, r.form_id, r.direction_id) == (
        "pfs", "tumour_burden_recist", "time_to_event", "longer_is_better")
    assert (r.response_criteria_id, r.assessor_id) == ("recist_1_1", "bicr")
    assert r.response_criteria_match_method == "syntactic_rule"  # read from the description


@pytest.mark.parametrize("text, criteria", [
    ("ORR per RECIST v1.1", "recist_1_1"),
    ("ORR per RECIST version 1.1", "recist_1_1"),
    ("ORR per RECIST 1.0", "recist_1_0"),
    ("ORR per RECIST", "recist"),
    ("ORR per iRECIST", "irecist"),
    ("Intracranial ORR per RANO-BM", "rano_bm"),
    ("Complete response rate per Lugano 2014", "lugano_2014"),
    ("Overall response rate per IMWG criteria", "imwg"),
    ("Objective response rate", None),
])
def test_response_criteria(rules, text, criteria):
    assert _conform(rules, text).response_criteria_id == criteria


@pytest.mark.parametrize("text, assessor", [
    ("PFS per BICR", "bicr"),
    ("PFS assessed by independent review committee", "bicr"),
    ("Investigator-assessed PFS", "investigator"),
    ("PFS as assessed by the investigator", "investigator"),
    ("PFS per investigator", "investigator"),
    # A comparator, not an assessor.
    ("PFS versus investigator's choice of chemotherapy", None),
    ("PFS per investigator's choice", None),
])
def test_assessor(rules, text, assessor):
    assert _conform(rules, text).assessor_id == assessor


@pytest.mark.parametrize("text, named, event", [
    ("Progression-free survival 2 (PFS2)", "pfs2", "disease_progression_or_death"),
    ("PFS2", "pfs2", "disease_progression_or_death"),
    ("Progression-free survival (PFS)", "pfs", "disease_progression_or_death"),
    ("Metastasis-free survival (MFS)", "mfs", "distant_metastasis_or_death"),
    ("Invasive disease-free survival (iDFS)", "dfs", "disease_recurrence_or_death"),
])
def test_oncology_named_endpoints(rules, text, named, event):
    r = _conform(rules, text)
    assert (r.named_endpoint_id, r.event_id, r.form_id) == (named, event, "time_to_event")


def test_immunology_rows_carry_no_qualifiers(rules):
    r = conform_row(rules, dict(nct_id="NCT00000000", outcome_type="PRIMARY",
                                measure="Percentage of participants with EASI-75 at Week 16", description=None,
                                time_frame="Week 16", population=None), ta_id="dermatology")
    assert (r.response_criteria_id, r.assessor_id) == (None, None)


def test_safety_rows_carry_no_assessor(rules):
    # Causality judged by the investigator is not how an endpoint's events were judged.
    r = conform_row(rules, dict(nct_id="NCT00000000", outcome_type="SECONDARY",
                                measure="Number of Participants With Treatment Emergent Adverse Events (TEAEs)",
                                description="Treatment-related TEAEs were determined by the investigator.",
                                time_frame=None, population=None), ta_id="oncology")
    assert r.assessor_id is None


def test_population_vocabularies_load(vocab_con):
    biomarkers = dict(vocab_con.execute("SELECT id, parent FROM vocab.biomarkers").fetchall())
    assert biomarkers["egfr_exon19_deletion"] == "egfr_mutation" and "kras_g12c" in biomarkers
    kinds = dict(vocab_con.execute("SELECT id, kind FROM vocab.treatment_settings").fetchall())
    assert kinds["adjuvant"] == "curative_intent" and kinds["first_line"] == "line_of_therapy"
    cites = vocab_con.execute("SELECT count(*) FROM vocab.response_criteria WHERE citation IS NULL").fetchone()[0]
    assert cites == 0


def test_kras_g12c_inhibitor_class(vocab_con):
    row = vocab_con.execute("SELECT kind, parent FROM vocab.drug_classes WHERE id = 'kras_g12c_inhibitor'").fetchone()
    assert row == ("mechanism", None)


@pytest.mark.parametrize("text, measurement", [
    # "EGFR" the receptor is not eGFR the kidney filtration rate.
    ("Number of Participants With PFS Events in EGFR-mutated Participants", "tumour_burden_recist"),
    ("Change from baseline in eGFR", "egfr"),
    # PD-L1 "TC" (tumour cells) is not total cholesterol.
    ("Overall Survival (OS) in PD-L1-TC >=1% patients", "vital_status"),
    ("Change from baseline in total cholesterol (TC)", "total_cholesterol"),
    # "Programmed death ligand" and "progression or death" are not vital status.
    ("DFS in Programmed Death Ligand-1 (PD-L1) Strong Positive Participants", "disease_recurrence"),
    ("Time From Randomization to Second Progression or Death (PFS2)", "disease_progression_event"),
    ("Landmark Overall Survival (LOS) at 1, 2, and 3 Years", "vital_status"),
])
def test_oncology_text_does_not_misfire_other_measurements(rules, text, measurement):
    assert _conform(rules, text).measurement_id == measurement
