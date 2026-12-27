# Tomato Boost analytics

## Budget optimiser and forecast

The Streamlit **Budget optimiser** tab recommends city-level spend moves at a
fixed weekly budget. It uses the latest eight weeks of average spend and
attributed GMV, with configurable city shift limits and an incrementality
assumption. The default factor is 0.50 / 3.55, based on the aggregate rollout
estimate and comparable naive ROAS. A concave logarithmic response curve is
assumed for each city and the allocation maximizes scenario GMV subject to
the limits. This is a planning scenario, not a measured city response or a
causal guarantee. Cities without positive spend and GMV retain their baseline.

The **GMV forecast** tab projects delivered GMV for one to eight weeks for all
cities or a selected city. It fits a damped linear trend on up to 12 recent
weeks. Approximate 80% intervals use horizon-specific 80th percentiles of
absolute rolling-origin forecast errors. The tab includes calibration sample
counts, backtest errors and mean absolute error. Small samples, structural
changes and overlapping backtest windows limit confidence in future coverage.

Run the planning tests with
`.\.venv\Scripts\python.exe -m pytest tests/test_planning.py -q`.

This workspace contains a local Streamlit dashboard with ads-team, restaurant,
and anomaly-alert views, plus a separate executive readout and business-question
report. The 12-question report includes the CFO memo. The executive readout
distinguishes attributed from incremental ad performance, recommends pricing and
targeting tests, and summarizes the week-21 Kolkata GMV investigation.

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

The **Anomaly alerts** tab flags city-week delivered GMV, order, or session
changes that differ by at least 15% from that city's trailing eight-week median
and have a robust z-score of at least 3 in magnitude. It exposes the observed
value, baseline, percent change, and score. The first eight weeks have no
trailing baseline; alerts are triage signals, not causal findings.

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

## Build the executive readout

The report checks its Q01-Q12 answer values against the read-only warehouse and
uses the reproducible incrementality and week-21 analysis outputs. Run those two
analysis commands first if their JSON outputs are missing or need refreshing.
Generate the separate two-page executive readout and the one-page business report
(CFO memo plus all 12 answers), along with the SQL audit table, with:

```powershell
.\.venv\Scripts\python.exe -m src.reports.build_cfo_report
```

Outputs:

- `outputs\executive_readout.pdf` — separate two-page M7 executive readout on incrementality, pricing/targeting, and the week-21 Kolkata incident.
- `outputs\CFO_Memo_and_12_Business_Questions.pdf` — one-page CFO memo plus all 12 validated business-question answers.
- `outputs\report_answers.csv` — validated Q01-Q12 answers with their SQL.
- `outputs\Complete_Project_Report.pdf` — consolidated public checklist report covering M1-M7, all 15 questions, the analysis results, bonus anomaly alerts, and evidence limitations.
- `outputs\AI_Interview_Walkthrough_Preparation.pdf` — supplementary speaking preparation for the post-submission walkthrough; it is not an evaluation deliverable.

The supplied source question file contains 15 questions. Per the revised scope,
the report covers Q01-Q12; Q13-Q15 remain in the full
`outputs\answer_table.csv`.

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

The dashboard and API can be hosted separately using the deployment steps below.

## AI analyst and API

The dashboard's **AI analyst** tab and the API use the same semantic contract at
`config\semantic_layer.yaml`. The API preserves the required
`POST /api/ask` response shape (`answer`, `value`, and `sql`); `value` may be a
number, label, or `null` when the analyst asks a clarification. SQL is limited to
one read-only `SELECT`, semantic-layer tables, and at most 200 returned rows.
SQLite is opened in read-only mode with a second authorizer that denies writes.

Start the API in a separate terminal:

```powershell
.\.venv\Scripts\python.exe -m uvicorn src.api:app --host 127.0.0.1 --port 8000
```

Example request:

```powershell
Invoke-RestMethod -Method Post `
  -Uri http://127.0.0.1:8000/api/ask `
  -ContentType "application/json" `
  -Body '{"question":"What was total GMV over the six months?"}'
```

Curated questions work without a model. Other questions use Google's native
Gemini `generateContent` API, including its JSON response schema, or an
OpenAI-compatible chat-completions provider. Google currently lists
`gemini-3.1-flash-lite` as eligible for its free tier; access is quota-limited,
and Google may use free-tier prompts and responses to improve its products.
Review Google's current
[Gemini API pricing and terms](https://ai.google.dev/gemini-api/docs/pricing)
before using it with sensitive data. Create a key in
[Google AI Studio](https://aistudio.google.com/apikey), then configure:

```powershell
$env:BOOST_LLM_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
$env:BOOST_LLM_MODEL = "gemini-3.1-flash-lite"
$env:BOOST_LLM_API_KEY = "your-gemini-api-key"
```

For Gemini, keep the base URL, model name, and API key aligned as shown. For
other providers, configure their OpenAI-compatible chat-completions base URL,
model, and key. Only the question and semantic definitions are sent to the
model; SQL execution and warehouse results stay local. Never commit API keys to
the repository.

The app automatically downloads the public source archive from the project
dataset URL and builds the ignored SQLite warehouse on first startup. Set
`BOOST_DATASET_URL` only when using a different archive containing the required
CSV files. Initial startup therefore takes longer than subsequent questions.

### Deploy the dashboard to Streamlit Community Cloud

1. Push this repository to a GitHub repository accessible to Streamlit Cloud.
2. In Streamlit Community Cloud, create an app for branch `main` and entry point
   `streamlit_app.py`.
3. In the app's **Settings → Secrets**, add:

   ```toml
   BOOST_LLM_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
   BOOST_LLM_MODEL = "gemini-3.1-flash-lite"
   BOOST_LLM_API_KEY = "your-gemini-api-key"
   ```

   Replace the example key with your Gemini API key. Enter it only in
   Streamlit's private secrets settings, not in a committed file. The app reads
   these settings and prepares the warehouse automatically.

### Deploy the `/api/ask` endpoint to Render

Streamlit Community Cloud serves the dashboard, not the FastAPI test-hook route.
The included `render.yaml` and `Dockerfile` define a separate Render API service:

1. In Render, create a **Blueprint** from the same GitHub repository.
2. When prompted, set the `BOOST_LLM_API_KEY` secret in Render's environment.
3. The API starts listening while it builds the warehouse in the background.
   Render's `GET /health` check stays unready until the warehouse is ready; the
   required analyst endpoint is `POST /api/ask`.
4. Test the deployed API, replacing the host with the URL Render assigns:

   ```powershell
   Invoke-RestMethod -Method Post `
     -Uri https://YOUR-RENDER-SERVICE.onrender.com/api/ask `
     -ContentType "application/json" `
     -Body '{"question":"What was total GMV over the six months?"}'
   ```

The included Render service uses the free plan, which may sleep when idle and
rebuild its ephemeral warehouse after a restart. Expect a slow first start while
the archive is downloaded and the database is built. For production, use a
persistent disk or managed warehouse and an always-on service plan. Streamlit
Cloud and Render each need their own private `BOOST_LLM_API_KEY` setting.

Run the curated evaluation locally with:

```powershell
.\.venv\Scripts\python.exe -m src.analytics.evaluate_ai_analyst
```

The 20-question report is a curated, in-sample semantic regression set, not an
independent human accuracy estimate or a measure of hidden-question performance.
