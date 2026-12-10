# Superstore Data Audit (Week 1)

SaturnX Academy internship project: Enterprise Data Onboarding & Multi-Source Quality Audit.

## Scope
Week 1 audit of Sample Superstore (9,994 rows x 21 columns, grain = one order line).

## Environment
The audit notebook was run in Google Colab, because local Python imports were blocked by device policy.
requirements.txt lists the packages installed in the local virtual environment; versions may differ from Colab's.

## Structure
- raw/ : original CSV (read-only, never edited)
- notebooks/01_data_audit_profiling.ipynb : audit checks and outputs
- docs/Week1_Audit_Pack.xlsx : Data Dictionary v0.1, Quality Checklist, Issue Log
- docs/week1_audit_summary.csv : summary of audit metrics
- cleaned/, scripts/ : empty until Week 2

## Control totals (for Week 2 reconciliation)
Sales 2,297,200.86 | Profit 286,397.02

## Data sources
- Sample Superstore CSV (raw/, included in this repo).
- Chen, D. (2015). Online Retail [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C5BW33 (CC BY 4.0). File used: Online Retail.xlsx. It is not stored in this repo because of its size; download it from UCI and place it in raw/.
