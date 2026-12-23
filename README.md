# Tomato Boost analytics

This workspace contains a local Streamlit dashboard with separate ads-team and
restaurant views, plus a one-page CFO readout for the first 12 questions in the
supplied business-question list. The report retains the SQL for each answer and
checks the query results against the displayed figures before it is generated.

## Requirements

From the project root, install the listed dependencies with:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

The dashboard uses the existing SQLite warehouse at
`data\processed\boost.sqlite`. Start it with:

```powershell
.\.venv\Scripts\python.exe -m streamlit run .\src\dashboard.py
```

Open the local URL printed by Streamlit. Use the **Ads team dashboard** tab for
market-level city/week trends and the **Restaurant dashboard** tab for a
restaurant's sales and Boost campaign performance. The restaurant selector lists
Boost advertisers and defaults to the one with the highest valid click spend.

## Build the warehouse from raw CSVs

Extract the seven supplied CSVs into `data\raw\`, as described in
`data\raw\README.md`, then build the SQLite warehouse:

```powershell
.\.venv\Scripts\python.exe -m src.analytics.build_warehouse
```

The default output is `data\processed\boost.sqlite`. If it already exists, the
builder refuses to overwrite it; add `--replace` to atomically replace it only
after a successful build and integrity checks. To build a separate copy, pass
`--output .\data\processed\boost-rebuild.sqlite`.

## Build the CFO readout

The report uses `outputs\answer_table.csv` and the SQLite warehouse. Regenerate
the one-page PDF and its 12-question SQL audit table with:

```powershell
.\.venv\Scripts\python.exe -m src.reports.build_cfo_report
```

Outputs:

- `outputs\executive_readout.pdf` — one-page CFO memo and 12 Q&A.
- `outputs\report_answers.csv` — those 12 answers with their SQL.

The supplied source question file contains 15 questions. Per the revised scope,
this report covers Q01–Q12; Q13–Q15 remain in the full `outputs\answer_table.csv`,
but are not part of this readout.

## Warehouse models and tests

The star-schema table grains, data dictionary, and metric decisions are documented
in `docs\data_dictionary.md`; `sql\schema.sql` is the SQLite schema contract.
Run model and data-quality checks with:

```powershell
.\.venv\Scripts\python.exe -m pytest .\tests\test_warehouse.py -q
```

Schema checks run without source data. Integration checks use the local
`data\processed\boost.sqlite` warehouse read-only and are skipped with a reason
when it is not present. The builder test creates a small temporary source dataset
and verifies the end-to-end transforms; to run integration checks on the supplied
data, build the warehouse first.

## Reproduce the incrementality analysis

Run the staggered-rollout difference-in-differences analysis, including the
city-cluster bootstrap confidence intervals and parallel-trend slope check:

```powershell
.\.venv\Scripts\python.exe -m src.analytics.analyze_incrementality
```

The script reads `data\processed\boost.sqlite` read-only and writes
`outputs\incrementality.json`. It records the bootstrap seed and settings. To
change the number of replicates or seed, pass `--bootstrap-replicates` or
`--seed`; the default run uses 10,000 replicates and seed `20261222`.

## Reproduce the week-21 root-cause analysis

Recompute the Kolkata week-20/21 GMV decomposition and app-version segment
counterfactual with:

```powershell
.\.venv\Scripts\python.exe -m src.analytics.analyze_week21_root_cause
```

The script reads the warehouse read-only and writes `outputs\week21_root_cause.json`.
It decomposes GMV sequentially into traffic, orders per session, and order value;
the Android version comparison is reported as a diagnostic counterfactual, not a
causal estimate.

## Interpretation

Attributed ROAS is not incremental ROAS. The rollout estimate is uncertain and
its confidence interval includes zero; use controlled holdouts before changing
pricing based on causal-return claims. The Kolkata Android-version finding is a
diagnostic lead, not proof of cause.

This workspace serves the dashboard locally. Public hosting and a public GitHub
repository are not configured here.
