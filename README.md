# Tomato Boost analytics

This workspace contains a local Streamlit dashboard and a one-page CFO readout for
the first 12 questions in the supplied business-question list. The report retains
the SQL for each answer and checks the query results against the displayed figures
before it is generated.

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

Open the local URL printed by Streamlit. The sidebar filters by city and analysis
week. The URL can also be opened in an incognito browser on the same machine while
the local server is running.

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

## Interpretation

Attributed ROAS is not incremental ROAS. The rollout estimate is uncertain and
its confidence interval includes zero; use controlled holdouts before changing
pricing based on causal-return claims. The Kolkata Android-version finding is a
diagnostic lead, not proof of cause.

This workspace serves the dashboard locally. Public hosting and a public GitHub
repository are not configured here.
