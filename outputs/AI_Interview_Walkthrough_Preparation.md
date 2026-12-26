# Tomato Boost AI Interview and 20-Minute Walkthrough Preparation

Prepared from the repository code and reproducible output files. Use this as a
speaking guide, not as a script to memorize.

## 1. One-sentence project summary

"I built a read-only SQLite analytics product for the Tomato Boost team: raw CSV
files become a tested star schema, the warehouse powers two dashboards and a
text-to-SQL API, and two reproducible analyses separate attributed sales from
causal incrementality and diagnose the Kolkata week-21 GMV dip."

## 2. The 20-minute walkthrough

### Minutes 0-2: Objective and scope

Say:

"The brief had 15 questions, a natural-experiment problem, a large week-21
anomaly, dashboards, an AI analyst, and an executive recommendation. I used
conventions only when the brief was ambiguous and documented them."

Key deliverables:

- Star-schema warehouse and data-quality tests
- 15 answered questions; Q01-Q12 in the CFO report and all 15 in the answer table
- Difference-in-differences incrementality
- Kolkata week-21 GMV decomposition
- Ads, restaurant, anomaly, and AI-analyst views
- Read-only FastAPI endpoint
- Separate executive PDF and CFO/12-question PDF

### Minutes 2-5: Architecture

Walk the data path:

1. Download/extract the supplied CSV archive.
2. Canonicalize and load source data.
3. Build dimensions and facts in SQLite.
4. Add a city-week mart.
5. Reconcile data and validate constraints.
6. Read the warehouse through dashboards, reports, SQL analysis, and the API.

Useful files:

- `src/analytics/build_warehouse.py`
- `sql/schema.sql`
- `docs/data_dictionary.md`
- `docs/analysis.md`
- `src/api.py`
- `src/analytics/ai_analyst.py`
- `config/semantic_layer.yaml`

### Minutes 5-8: Data-model decisions

Say:

"GMV means delivered net GMV: items plus delivery fee minus discount. Ad spend
means cost for clicks inside inclusive campaign dates. CTR means valid clicks
divided by served impressions. Conversion means delivered attributed orders
divided by valid clicks."

Explain attribution:

- Latest eligible click for the same customer and restaurant
- Click is on or before the order
- Order is within seven days
- Order status is delivered
- Missing customer IDs cannot be attributed

Mention data corrections:

- Canonicalized duplicate order IDs
- 368 clicks outside campaign dates were excluded
- 1,200 repeated order rows were resolved deterministically
- Pre-campaign spend was excluded

Do not call this causal.

### Minutes 8-12: Why the incrementality estimate is believable

Start with the design:

"The four early cities - Bengaluru, Chennai, Hyderabad, and Pune - launched
Boost in analysis week 9. The five later cities provide control observations
until week 17. I use weeks 1-8 as pre-period and weeks 9-16 as post-period."

Estimate:

- Treatment effect: approximately +59.1 delivered orders per treated city-week
- Incremental total: approximately 1,891 delivered orders
- Incremental delivered GMV: approximately INR 956,562
- Incremental ROAS: approximately 0.50x
- 95% city-cluster-bootstrap interval: -0.07x to 1.09x
- Valid treatment-period spend: INR 1,904,664

Compare with sales:

- Same-period naive attributed ROAS: 3.55x
- Full-period sales-style seven-day attributed ROAS: 3.75x
- These are attribution ratios, not incremental ROAS

Explain parallel trends:

"I compared city-specific linear pre-treatment slopes. The delivered-orders
slope difference was 1.48 per week with a 95% interval from -6.81 to 10.47,
and both GMV and sessions intervals included zero. I therefore found no
statistically detectable differential pre-trend."

Explain why it is believable:

- Staggered launch creates a timing comparison
- It uses changes, then removes the control-city change
- The model is balanced and equal-city-weighted
- It includes uncertainty at the city-cluster level
- It was tested for pre-period slope differences
- The result is internally negative/uncertain rather than a sales-compatible story

Explain its limitations:

- Only nine city clusters
- Bootstrap resamples four treatment and five control cities
- No randomized allocation
- Parallel trends are not proven
- Concurrent city-specific shocks remain possible
- The estimate is directional and should lead to controlled holdouts

### Minutes 12-15: Week-21 correlation versus causation

Give the finding:

"Kolkata GMV fell from INR 1,886,167 in week 20 to INR 1,495,020 in week 21:
down INR 391,147 or 20.7%. The result was concentrated in Kolkata; all-India
GMV rose 0.59%."

Give the decomposition:

- Traffic effect: approximately -INR 27,049
- Conversion effect: approximately -INR 333,940
- Order-value effect: approximately -INR 30,158
- Total: approximately -INR 391,147

Say:

"The dip is mainly conversion, not traffic or order value."

Explain the Android diagnostic:

- Android 7.4.0 had 7,606 sessions and 710 delivered orders
- Its orders-per-session rate was 9.3%
- Android 7.4.1 had 349 orders from 2,032 sessions: 17.2%
- Applying 7.4.1's rate to 7.4.0 implies about 596 missing orders
- At Android 7.4.0 average order value, that implies about INR 333,849, or 85.4%
  of the observed GMV decline

Then carefully state causality:

"This is a segment counterfactual and a strong diagnostic lead, not proof that
Android 7.4.0 caused the decline. The app-version comparison is confounded with
release timing and user mix. Rainfall also rose. To prove cause, check crash
and funnel logs and run a controlled app-version rollout or rollback."

Answer the likely "correlation or causation?" question:

"The version association is correlational. The GMV decomposition describes what
changed, but it does not assign a cause. The planted operational issue is a
lead, not a causal finding."

### Minutes 15-17: AI analyst

Explain it in three layers:

1. Curated questions are resolved exactly from the answer table and semantic
   contract.
2. Other questions are sent to an OpenAI-compatible model with the YAML semantic
   contract.
3. The model's SQL is parsed, limited to one read-only SELECT, checked against
   allowlisted tables/functions, executed in read-only SQLite mode, and capped
   at 201 candidate rows.

The result shape is:

`{"answer":"<text>","value":<number or label or null>,"sql":"<SQL>"}`.

Safety behavior:

- Writes are refused
- Ambiguous ROAS/conversion/sales requests ask one clarification
- Qualified database names and attached databases are rejected
- Mutations and dangerous functions are rejected
- SQLite authorizer denies write actions and non-semantic-table reads
- Query execution has a timeout

Accuracy:

- 20 of 20 curated examples passed
- This is an in-sample semantic regression, not independent or hidden accuracy

### Minutes 17-19: Dashboards and reports

Say:

"The ads dashboard shows GMV, spend, attributed ROAS, CTR, conversion, and
weekly trends. The restaurant dashboard shows one restaurant's sales and
campaign performance. The anomaly tab uses a trailing eight-week median and
robust z-score and flagged Kolkata week 21 for GMV and orders."

Mention anomaly thresholds:

- Percent change of at least 15% from the city's trailing eight-week median
- Robust z-score magnitude of at least 3
- Triage signals only, not causal findings

Mention reports:

- Two-page executive readout
- One-page CFO memo plus 12-question report
- Public GitHub repo and hosted dashboard/API links

### Minute 20: Recommendation and close

Recommended action:

"Do not use 3.75x as the causal selling claim or change blanket pricing from
it. Keep spend caps, run restaurant-level randomized holdouts, and price from
incremental contribution margin. Use city/cuisine rankings as hypotheses. Fix
or investigate Android 7.4.0 and monitor the funnel."

## 3. Probable interview questions and short answers

### What is Boost's true ROAS?

"There are two different numbers. Sales-style seven-day attributed ROAS is
3.75x over the full period. The staggered-rollout incremental estimate is
about 0.50x, with a 95% interval of -0.07x to 1.09x. The latter is causal
directional evidence, but it is uncertain."

### Why did you not compare advertiser versus non-advertiser restaurants?

"That comparison is self-selection and not a credible causal estimate.
Restaurant size, onboarding, cuisine, demand, and city may differ. I used the
staggered rollout to estimate incrementality."

### Why are cities better than restaurants for the difference-in-differences unit?

"The rollout stagger is observed at city level: the early cities launched in
week 9 and the later cities remained controls through week 16. It also keeps
the estimate balanced and avoids mixing units. The cost is few city clusters
and less precision."

### What exactly is parallel trends?

"It means the treatment and control cities would have followed similar
pre-treatment trends if the early launches had not happened. It is an
assumption, not a result proven by a test."

### Did you prove parallel trends?

"No. I tested for differential linear pre-treatment slopes and did not detect
material differences. That is supportive evidence, not proof."

### Why not use six months for the incrementality estimate?

"The early and later launches overlap after week 17, so the clean staggered
comparison is weeks 1-16. I use the balanced pre-period and post-period only,
with later cities as controls."

### What is the GMV decomposition formula?

"I use sessions times delivered orders per session times delivered net GMV per
order. I apply traffic first, conversion second, and order value third, so the
three effects reconcile exactly to the observed change."

### How did you find Android 7.4.0?

"I drilled from city-level GMV into orders and sessions and then by platform,
app version, and week. Android 7.4.0 showed a sharp conversion-rate break."

### Is Android 7.4.0 proven causal?

"No. It is a diagnostic counterfactual based on 7.4.1 in the same city/week.
The correlation could reflect user mix, release timing, rain, or another
concurrent change."

### What would you do next after the dip?

"Check crash, payment, checkout, and API funnel metrics for Android 7.4.0;
compare device and user segments; inspect the release logs; and roll back or
controlled-release the suspected version. Confirm the shortfall in an
experiment or controlled validation."

### How would you improve the ad pricing decision?

"Use randomized restaurant-level holdouts and compare incremental contribution
margin. Do not set a blanket CPC based on attributed ROAS."

### How does text-to-SQL work?

"The question is matched against curated examples or sent to an
OpenAI-compatible model. The model receives the semantic YAML. SQL is parsed,
restricted, and executed locally. Results stay in the warehouse process."

### What happens if the model generates bad SQL?

"It may be rejected before execution for mutation, wrong tables, SQL comments,
dangerous functions, attachments, or result-limit violations. SQLite also
opens read-only and uses an authorizer."

### What happens for write requests?

"The application rejects delete, drop, insert, update, alter, create, truncate,
and similar requests before invoking the model."

### What happens for ambiguous questions?

"It asks for clarification. For example, generic 'ROAS' asks whether the user
means attributed or incremental ROAS. Generic conversion asks whether it means
attributed order conversion or session conversion."

### How accurate is the AI analyst?

"It scored 20/20 on the curated semantic regression set. That is a reproducible
in-sample test, not an independent hidden-test guarantee."

## 4. One honest wrong-answer or known limitation to explain

Prepare this exact honest answer:

"We did not have a demonstrated wrong answer among the 20 curated questions.
If I show one weakness instead of pretending the analyst is perfect, Q11 is a
good example: the answer text reports both cancelled and payment-failed shares,
but the configured headline `value` stores only the cancelled-share result.
The accuracy check is also designed around the cancelled value for that
two-metric question. That is a headline extraction limitation, not a hidden
SQL or data error."

Alternative if an interviewer asks for a hidden-style failure:

"I would expect the main failure risk to be a semantically valid but metric-
wrong answer for an out-of-scope question. The safeguard is to ask for
clarification and validate the SQL against the semantic allowlist; it should
not return a mutation or warehouse data outside its contract."

Do not say 20/20 proves hidden-question accuracy.

## 5. One wrong answer: if they want you to actually invent a realistic example

Do not invent a result from the project. Instead say:

"I would not claim to know a wrong answer when the 20 curated tests were
20/20. The defensible example is a known presentation limitation around Q11,
where the headline field does not represent both requested measures."

This is stronger than fabricating an incorrect GMV or ROAS number.

## 6. Demo commands

Local dashboard:

`.\.venv\Scripts\python.exe -m streamlit run .\src\dashboard.py`

Run tests:

`.\.venv\Scripts\python.exe -m pytest .\tests -q`

Local API:

`.\.venv\Scripts\python.exe -m uvicorn src.api:app --host 127.0.0.1 --port 8000`

API example:

`POST http://127.0.0.1:8000/api/ask`

```json
{"question":"What was total GMV over the six months?"}
```

## 7. Linked repository evidence

- Incrementality: `outputs/incrementality.json`
- Week-21 root cause: `outputs/week21_root_cause.json`
- 15 question answers: `outputs/answer_table.csv`
- AI test report: `outputs/ai_accuracy.json`
- Business report: `outputs/CFO_Memo_and_12_Business_Questions.pdf`
- Executive readout: `outputs/executive_readout.pdf`
- Metric definitions: `config/semantic_layer.yaml`
- Data dictionary: `docs/data_dictionary.md`
- Analysis decisions: `docs/analysis.md`

