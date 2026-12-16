"""Dermatology responder definitions: the form, every condition of a compound
threshold, and the instrument.

The titles are the registered primary outcomes of the dupilumab SOLO 1
(NCT02277743), CHRONOS (NCT02260986) and AD-1526 (NCT03054428) trials and of
later programmes that use the validated IGA for atopic dermatitis (vIGA-AD).
"""

from __future__ import annotations

import json

import duckdb
import pytest

from clinical_endpoints.conform import text as textmod
from clinical_endpoints.conform import threshold
from clinical_endpoints.conform.pipeline import (
    ConformedEndpoint,
    conform_row,
    run_conform,
)
from clinical_endpoints.conform.rules import load_rules
from clinical_endpoints.vocab.loader import (
    default_vocab_dir,
    load_vocab,
    write_vocab_tables,
)

SOLO_1 = (
    "Percentage of Participants With Investigator's Global Assessment (IGA) Score of \"0\" or \"1\" "
    "and Reduction From Baseline of ≥2 Points at Week 16"
)
AD_1526 = (
    "Percentage of Participants With Investigator's Global Assessment (IGA) 0 or 1 "
    "(and Reduction From Baseline of ≥2 Points) at Week 16"
)
VIGA = (
    "Percentage of Participants With Validated Investigator Global Assessment for Atopic Dermatitis "
    "(vIGA-AD) Score of 0 or 1 With a ≥2-point Improvement From Baseline at Week 16"
)


@pytest.fixture(scope="module")
def con():
    connection = duckdb.connect(":memory:")
    for schema in ("raw", "vocab", "conformed"):
        connection.execute(f"CREATE SCHEMA {schema}")
    vocab_dir = default_vocab_dir(__file__)
    write_vocab_tables(connection, load_vocab(vocab_dir), vocab_dir=vocab_dir)
    return connection


@pytest.fixture(scope="module")
def rules(con):
    return load_rules(con)


def _conform(rules, measure, time_frame="Week 16", description=None) -> ConformedEndpoint:
    row = {"nct_id": "NCT_X", "outcome_type": "PRIMARY", "measure": measure, "description": description,
           "time_frame": time_frame, "population": None}
    result = conform_row(rules, row, ta_id="dermatology")
    assert isinstance(result, ConformedEndpoint), result
    return result


# ------------------------------------------------------------------- form


@pytest.mark.parametrize(
    "measure",
    [
        SOLO_1,
        AD_1526,
        VIGA,
        "Percentage of Participants With Investigator's Global Assessment (IGA) 0 or 1 at Week 16",
        "Percentage of Participants With Static Physician's Global Assessment (sPGA) Score of 0 or 1 at Week 16",
        "Proportion of participants with IGA 0/1 at week 16",
        "Proportion of participants with a PGA of clear or almost clear",
        # tralokinumab ECZTRA 1
        "Subjects With Investigator's Global Assessment (IGA) Score of 0 (Clear) or 1 (Almost Clear) at Week 16",
        "Percentage of Participants With Eczema Area and Severity Index-50 (EASI-50) (>= 50% Reduction in EASI Score) at Week 36",
        # upadacitinib Measure Up 1 and nemolizumab ARCADIA 2
        "Main Study: Percentage of Participants Achieving at Least a 75% Reduction in Eczema Area and Severity Index Score (EASI 75) at Week 16",
        "Main Study: Percentage of Participants Achieving a 90% Reduction From Baseline in EASI Score (EASI 90) at Week 16",
        "Percentage of Participants With Investigator's Global Assessment (IGA) Success at Week 16: Intent-To-Treat (ITT) Population",
    ],
)
def test_global_assessment_responder_titles_are_responder_proportions(rules, measure):
    normalised = textmod.normalise(measure, rules.normalisation_steps)
    assert rules.form_matcher.match(normalised).term_id == "responder_proportion"


def test_a_responder_title_beats_the_change_implied_by_its_time_frame(rules):
    """CHRONOS registers "Baseline to Week 16" as the time frame, which on its
    own implies a change from baseline; the title's responder wording wins."""
    result = _conform(rules, SOLO_1, time_frame="Baseline to Week 16")
    assert result.form_id == "responder_proportion"
    assert result.direction_id == "increase_is_better"


def test_a_plain_percent_change_title_is_still_a_percent_change(rules):
    normalised = textmod.normalise("Percent Change From Baseline in EASI Score at Week 16", rules.normalisation_steps)
    assert rules.form_matcher.match(normalised).term_id == "percent_change_from_baseline"


def test_a_scale_range_alone_is_not_a_responder(rules):
    """"0 or 1" needs a global-assessment word in front of it."""
    normalised = textmod.normalise("Mean score of 0 or 1 on the stool consistency scale", rules.normalisation_steps)
    hit = rules.form_matcher.match(normalised)
    assert hit is None or hit.term_id != "responder_proportion"


# ------------------------------------------------------ compound thresholds


def _components(text):
    return [(c.kind, c.comparator, c.value, c.unit) for c in threshold.parse_threshold_components(text)]


@pytest.mark.parametrize(
    "text,expected",
    [
        (SOLO_1, [("absolute", "<=", 1.0, None), ("change", ">=", 2.0, "points")]),
        (AD_1526, [("absolute", "<=", 1.0, None), ("change", ">=", 2.0, "points")]),
        (VIGA, [("absolute", "<=", 1.0, None), ("change", ">=", 2.0, "points")]),
        (
            "Percentage of Participants With Eczema Area and Severity Index-75 (EASI-75) (≥75% Improvement From Baseline) at Week 16",
            [("percent_change", ">=", 75.0, "%")],
        ),
        (
            "Percentage of Participants With Improvement (Reduction From Baseline) of Weekly Average of Daily Worst Itch Score ≥3 Points at Week 16",
            [("change", ">=", 3.0, "points")],
        ),
        (
            "Percentage of Participants With Weekly Average of Peak Daily Pruritus NRS Score Increased by 3 or More Points From Baseline",
            [("change", ">=", 3.0, "points")],
        ),
        ("Proportion of patients achieving PASI 90 at week 12", [("percent_change", ">=", 90.0, "%")]),
        ("Proportion of subjects with HbA1c < 7%", [("absolute", "<", 7.0, "%")]),
        ("Proportion of participants with COVID-19 hospitalisation", []),
        ("Response rate", []),
    ],
)
def test_threshold_components(text, expected):
    assert _components(text) == expected


def test_components_record_the_stated_sense():
    by_kind = {c.kind: c for c in threshold.parse_threshold_components(SOLO_1)}
    assert by_kind["change"].sense == "decrease"
    assert by_kind["absolute"].text.endswith('"0" or "1"')


def test_the_scalar_threshold_columns_are_unchanged(rules):
    """threshold_comparator/value/unit keep the first explicit comparator, as
    before; threshold_components carries the whole criterion."""
    result = _conform(rules, SOLO_1)
    assert (result.threshold_comparator, result.threshold_value) == (">=", 2.0)
    components = json.loads(result.threshold_components)
    assert [(c["kind"], c["comparator"], c["value"]) for c in components] == [
        ("absolute", "<=", 1.0),
        ("change", ">=", 2.0),
    ]


def test_components_are_empty_when_the_form_expects_no_threshold(rules):
    result = _conform(rules, "Percent Change From Baseline in EASI Score at Week 16")
    assert result.threshold_components is None


def test_threshold_components_land_in_conformed_endpoints(con):
    con.execute("DROP TABLE IF EXISTS raw.design_outcomes")
    con.execute(
        "CREATE TABLE raw.design_outcomes "
        "(nct_id VARCHAR, outcome_type VARCHAR, measure VARCHAR, time_frame VARCHAR, "
        "description VARCHAR, population VARCHAR)"
    )
    con.execute("INSERT INTO raw.design_outcomes VALUES ('NCT02277743', 'primary', ?, 'Week 16', NULL, NULL)", [SOLO_1])
    run_conform(con)
    rows = con.execute(
        """
        SELECT c.kind, c.comparator, c.value
        FROM conformed.endpoints,
             unnest(from_json(threshold_components,
               '[{"kind":"VARCHAR","comparator":"VARCHAR","value":"DOUBLE","unit":"VARCHAR"}]')) AS t(c)
        WHERE nct_id = 'NCT02277743'
        """
    ).fetchall()
    assert sorted(rows) == [("absolute", "<=", 1.0), ("change", ">=", 2.0)]


# ------------------------------------------------------------- instruments


def test_viga_ad_is_its_own_measurement(rules):
    assert _conform(rules, VIGA).measurement_id == "viga_ad"


def test_a_bare_iga_stays_the_generic_global_assessment(rules):
    assert _conform(rules, SOLO_1).measurement_id == "physicians_global_assessment_skin"


def test_daily_worst_itch_score_is_the_itch_nrs(rules):
    measure = "Percentage of Participants With Improvement (Reduction From Baseline) of Weekly Average of Daily Worst Itch Score ≥4 Points at Week 16"
    assert _conform(rules, measure).measurement_id == "itch_numeric_rating_scale"
