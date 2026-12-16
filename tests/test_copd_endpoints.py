"""COPD endpoints: the annualised exacerbation rate however it is titled,
CAT and SGRQ responders, and the SGRQ's spelled-out names.

The titles are registered outcomes of the mepolizumab METREX (NCT02105948)
and METREO (NCT02105961) trials, roflumilast RE2SPOND (NCT01443845) and the
dupilumab BOREAS (NCT03930732) and NOTUS (NCT04456673) trials.
"""

from __future__ import annotations

import duckdb
import pytest

from clinical_endpoints.conform.pipeline import ConformedEndpoint, conform_row
from clinical_endpoints.conform.rules import load_rules
from clinical_endpoints.vocab.loader import default_vocab_dir, load_vocab, write_vocab_tables


@pytest.fixture(scope="module")
def rules():
    con = duckdb.connect(":memory:")
    for schema in ("raw", "vocab", "conformed"):
        con.execute(f"CREATE SCHEMA {schema}")
    vocab_dir = default_vocab_dir(__file__)
    write_vocab_tables(con, load_vocab(vocab_dir), vocab_dir=vocab_dir)
    return load_rules(con)


def _conform(rules, measure, time_frame="Week 52", description=None) -> ConformedEndpoint:
    row = {"nct_id": "NCT_X", "outcome_type": "PRIMARY", "measure": measure, "description": description,
           "time_frame": time_frame, "population": None}
    out = conform_row(rules, row, ta_id="respiratory")
    assert isinstance(out, ConformedEndpoint), out
    return out


@pytest.mark.parametrize("measure, time_frame", [
    # METREO: the time frame alone used to make this a time-to-event endpoint.
    ("Rate of Moderate or Severe Exacerbations", "From randomization to Week 52"),
    # RE2SPOND: and "Baseline to Week 52" a change from baseline.
    ("Rate of Moderate or Severe COPD Exacerbations Per Patient Per Year.", "Baseline to Week 52"),
    ("Rate of COPD Exacerbations Requiring Emergency Department (ED) Visits and/or Hospitalizations (Hosp)",
     "From randomization to Week 52"),
    ("Annualized Rate of Moderate or Severe Chronic Obstructive Pulmonary Disease (COPD) Exacerbations Over the "
     "52-Week Treatment Period", "Baseline up to Week 52"),
])
def test_an_exacerbation_rate_is_an_event_rate(rules, measure, time_frame):
    e = _conform(rules, measure, time_frame)
    assert (e.measurement_id, e.form_id, e.direction_id) == ("disease_exacerbation", "event_rate",
                                                              "decrease_is_better")


def test_a_rate_of_participants_is_not_an_event_rate(rules):
    assert _conform(rules, "Rate of Participants With Moderate or Severe Exacerbations").form_id != "event_rate"


def test_time_to_first_exacerbation_stays_time_to_event(rules):
    assert _conform(rules, "Time to First Moderate or Severe COPD Exacerbation During the 52-Week Treatment Period",
                    "Baseline up to Week 52").form_id == "time_to_event"


def test_cat_responders_are_a_responder_proportion(rules):
    e = _conform(rules, "Percentage of COPD Assessment Test (CAT) Responders With >=2 Point Reduction From "
                        "Baseline at Week 52", "Baseline, Week 52",
                 "CAT responders were participants with a change from baseline of at least 2 points")
    assert (e.measurement_id, e.form_id) == ("copd_assessment_test", "responder_proportion")


@pytest.mark.parametrize("measure", [
    "Percentage of Participants With Saint George's Respiratory Questionnaire Improvement ≥4 Points at Week 52",
    "Change From Baseline in Mean Total St. George's Respiratory Questionnaire Score",
])
def test_sgrq_spelled_out(rules, measure):
    assert _conform(rules, measure).measurement_id == "st_georges_respiratory_questionnaire"
