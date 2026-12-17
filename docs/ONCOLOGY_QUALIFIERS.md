# Oncology qualifiers and population vocabularies

Added for the endpoint-designer NSCLC pilot (its `docs/ONCOLOGY.md`,
milestone O2). Two things an oncology endpoint carries that the immunology
dimensions had no place for, and two vocabularies for the populations and
indications oncology trials are narrowed by.

## Qualifiers on a conformed endpoint

| column | vocabulary | example |
|---|---|---|
| `response_criteria_id` | `vocab/response_criteria.yaml` | `recist_1_1`, `irecist`, `rano_bm`, `lugano_2014`, `imwg` |
| `assessor_id` | `vocab/assessors.yaml` | `bicr`, `investigator` |

Each has a `_match_method` column beside it, and both are on
`conformed.endpoints` and `conformed.endpoint_results`.

They are qualifiers, not part of the endpoint's identity. PFS per RECIST 1.1
by BICR and PFS per RECIST 1.1 by the investigator are the same endpoint read
by different people: they share the named endpoint (`pfs`), the measurement
(`tumour_burden_recist`), the form and the event. So the SAME_MEASUREMENT
joins and the results linking ignore the qualifiers. Regulators weigh them,
though: FDA asks for BICR when the investigator is unblinded. That is why
they are kept on the row.

Both resolve like `derivation`. The cascade runs measure, then description,
then NULL (`fallback: none` in `matching.yaml`). They are never inferred from
the measurement, the disease or the therapeutic area: a row that names no
criteria has NULL, not `recist_1_1`.

Matching decisions:

- **Versions before the bare name.** `recist_1_1` and `recist_1_0` come
  before `recist` (version not stated) in `match_precedence`. RECIST 1.0 and
  1.1 count target lesions differently, so a bare "RECIST" is not assumed to
  be 1.1.
- **"Investigator" alone is not an assessor.** "Investigator's choice of
  chemotherapy" names a comparator. The investigator term matches
  "investigator-assessed", "assessed by the investigator" and "per
  investigator" (not followed by "'s choice"), never the bare word.
- **Efficacy only.** A row whose measurement is in the safety domain carries
  neither qualifier: "treatment-related TEAEs were determined by the
  investigator" judges causality, not the endpoint's events. Without this
  rule, 19 atopic dermatitis and COPD adverse-event rows would have gained
  an assessor.
- **Every criteria term carries `citation`**: the publication that defines
  the rule set. The validator enforces this.

## Named endpoints and the RECIST fix

- `pfs2` (progression-free survival 2) is listed before `pfs`, because named
  endpoints are matched in file order. Event: the PFS event union. Default
  measurement: the disease-agnostic progression event.
- `mfs` (metastasis-free survival, DMFS), with new events
  `distant_metastasis` and `distant_metastasis_or_death`.
- iDFS ("invasive disease-free survival") is a `dfs` synonym, as iBCFS
  already was.
- `tumour_burden_recist` gains "Response Evaluation Criteria in Solid
  Tumors/Tumours" as a synonym. A PFS description that says "documented
  disease progression per Response Evaluation Criteria in Solid Tumors
  version 1.1" used to resolve to `disease_progression_event` on longest
  match, because the bare "RECIST" was too short to win. It now resolves to
  `tumour_burden_recist`, the measurement PFS and ORR share.

KEYNOTE-024's registered primary ("Progression Free Survival (PFS) Rate at
Month 6", with the description above) now conforms to:

- named endpoint `pfs`
- measurement `tumour_burden_recist`
- form `time_to_event`
- direction `longer_is_better`
- response criteria `recist_1_1`
- assessor `bicr`

## Oncology words that matched other measurements

NSCLC registry titles misfired on four measurements. Each now has a
`not_if_matches` veto:

- **`egfr` (kidney eGFR):** "eGFR" is not all caps, so it matched case-blind.
  It no longer matches "EGFR-mutated", "EGFR TKI" or "exon 19 ... EGFR".
- **`total_cholesterol` ("TC"):** no longer matches "PD-L1-TC ≥1%".
- **`vital_status` ("death"):** no longer matches "Programmed Death
  Ligand-1" or "progression/recurrence/therapy or death". The death there is
  a component of the named endpoint's event union, not the measurement.
- **`length_of_stay` ("LOS"):** no longer matches "Landmark Overall Survival
  (LOS)".

## Population vocabularies (not read by `conform_row`)

| file | what | notes |
|---|---|---|
| `biomarkers.yaml` | gene alterations (EGFR exon 19 deletion, L858R, exon 20 insertion, T790M; ALK, ROS1, RET, NTRK, KRAS G12C, BRAF V600E, MET exon 14), PD-L1 scores (TPS, CPS, TC), MSI-H, TMB-high | A cut-point is not part of the term: "PD-L1 TPS ≥50%" is `pd_l1_tps` with a threshold. `parent` rolls an EGFR variant up to `egfr_mutation`. |
| `treatment_settings.yaml` | neoadjuvant, perioperative, adjuvant, consolidation; first line, maintenance, second line, third line or later | `kind` separates curative-intent settings from lines of therapy. |

These name the facets an oncology indication is narrowed by ("adjuvant
treatment of resected EGFR exon 19 deletion NSCLC"), so a label's indication,
a trial's eligibility and a precedent query can share ids. NCIt codes are not
recorded yet.

## Drug classes

- New class `kras_g12c_inhibitor` (mechanism). It has no
  `tyrosine_kinase_inhibitor` parent, because KRAS is a GTPase.
- Mapped to the new class: sotorasib, adagrasib, divarasib, olomorasib,
  garsorasib, glecirasib, fulzerasib.
- Added to `egfr_inhibitor`: mobocertinib and sunvozertinib (EGFR exon 20).
- Matching is by name only. There is no "-rasib" stem rule, because that INN
  stem covers RAS inhibitors that are not G12C-selective.
