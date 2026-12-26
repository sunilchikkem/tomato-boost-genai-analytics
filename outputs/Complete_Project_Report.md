# Tomato Boost Complete Project Report

## Deliverables and status

| Area | Status | Evidence |
|---|---|---|
| M1 data models | Complete | SQLite star schema, data dictionary, metric definitions, warehouse tests, foreign-key and integrity checks |
| M2 15 questions | Complete | Q01-Q15 in `answer_table.csv`; Q01-Q12 answers and SQL also validated in `CFO_Memo_and_12_Business_Questions.pdf` |
| M3 incrementality | Complete with honest uncertainty | Staggered-rollout city-week difference-in-differences, 10,000 city-cluster bootstrap replicates, pre-trend checks |
| M4 week-21 root cause | Complete as diagnostic analysis | GMV traffic-conversion-order-value decomposition and Kolkata Android 7.4.0 segment counterfactual |
| M5 dashboards | Complete | Ads-team, restaurant, anomaly-alert, and AI-analyst views |
| M6 AI analyst | Implemented; hidden accuracy not proven | Semantic YAML, OpenAI-compatible text-to-SQL, read-only execution, ambiguity clarification, and 20 curated tests |
| M7 executive readout | Complete | Separate two-page PDF with attributed versus incremental ROAS and pricing/targeting recommendations |
| Bonus | One bonus implemented | Anomaly alerts for city-week GMV, orders, and sessions |

## M1: Data model and metric decisions

The warehouse is a SQLite star schema with city, date, analysis-week,
restaurant, and campaign dimensions. Fact tables cover orders, ad clicks,
impressions, attributed orders, sessions, calendar data, and a city-week mart.
The schema contract is in `sql/schema.sql`; the full dictionary is in
`docs/data_dictionary.md`.

- GMV: delivered net GMV = items value + delivery fee - discount
- Ad spend: cost of valid clicks inside inclusive campaign dates
- CTR: valid clicks / served impressions
- Conversion: distinct attributed delivered orders / distinct valid clicks
- Attributed ROAS: attributed delivered GMV / valid click spend
- Incremental ROAS: difference-in-differences incremental GMV / treated-period
  valid click spend

Ambiguous metrics are explicitly separated between attributed and incremental
ROAS, and between session conversion and attributed click conversion.

## M2: All 15 business questions

The repository's `outputs/answer_table.csv` contains all 15 questions, answers,
headline values, and SQL. The separate CFO document contains Q01-Q12; Q13-Q15
remain in the complete answer table.

Key values:

1. Delivered GMV: INR 438,146,397
2. Restaurants that ran Boost: 411
3. Overall CTR: 2.29%
4. Click-to-attributed-order conversion: 6.31%
5. Valid ad spend: INR 7,770,833
6. Sales-style attributed ROAS: 3.75x
7. Highest CTR city: Ahmedabad, 3.33%
8. Highest cuisine conversion: Pizza, 7.16%
9. Post-launch advertiser AOV difference: INR 7.89 higher, descriptive
10. Kolkata lowest week: week 21, down INR 391,147
11. Cancelled and payment-failed share: 3.95% and 1.59%
12. Highest-spend restaurant: RCHE093, INR 40,734
13. Top 10% advertiser spend share: 19.26%
14. Week-21 all-India GMV change: +INR 100,744 / +0.59%
15. Distinct attributed customers: 39,680

## M3: Incrementality

The early-rollout cities - Bengaluru, Chennai, Hyderabad, and Pune - launched in
analysis week 9. Ahmedabad, Delhi, Jaipur, Kolkata, and Mumbai remained controls
through week 16. The pre-period is weeks 1-8 and the post-period is weeks 9-16.

The equal-city-weighted difference-in-differences estimate is:

- Incremental delivered orders: 1,891.4, 95% city-bootstrap CI 236.6-3,431.0
- Incremental delivered GMV: INR 956,562, 95% CI -INR 141,991 to INR 2,076,449
- Incremental ROAS: 0.50x, 95% CI -0.07x to 1.09x
- Treated-period valid click spend: INR 1,904,663.64
- Same-period naive attributed ROAS: 3.55x

The full-period sales-style attributed ROAS is 3.75x. This is not a causal
counterfactual. It is kept separate from incremental ROAS.

Parallel-trend slope differences were 1.48 orders/week, INR 2,754 GMV/week, and
-18.44 sessions/week. All corresponding 95% city-bootstrap intervals included
zero. This does not prove parallel trends. The analysis has only nine city
clusters and the rollout was not randomized.

## M4: Week-21 root cause

Kolkata GMV declined 20.7%, from INR 1,886,167 to INR 1,495,020. Sessions fell
1.4%, delivered orders fell 19.1%, and average order value fell 2.0%.

The sequential traffic-conversion-order-value decomposition is:

- Traffic: approximately -INR 27,049
- Conversion: approximately -INR 333,940
- Order value: approximately -INR 30,158
- Reconciled total: -INR 391,147

Android 7.4.0 had 7,606 sessions and 710 delivered orders, or 9.3% orders per
session. Android 7.4.1 had 349 delivered orders from 2,032 sessions, or 17.2%.
Applying the 7.4.1 rate to 7.4.0 sessions implied approximately 596 missing
orders and INR 333,849 of missing GMV, or 85.4% of the observed drop.

This is a diagnostic segment counterfactual, not proof of causation. Rainfall
rose and release timing or user mix may be confounders. The operational lead
should be validated with release/funnel logs and a controlled rollback or
controlled rollout.

## M5 and M6: Dashboards and AI analyst

The Streamlit dashboard contains ads-team, restaurant, anomaly-alert, and
AI-analyst views. The API exposes `POST /api/ask` and returns:

`{"answer":"<text>","value":<headline number or label or null>,"sql":"<SQL>"}`.

SQL is restricted to one read-only SQLite SELECT, semantic-layer tables, numeric
limits, and an allowed function set. SQLite is opened in read-only URI mode and
write actions are denied by an authorizer. Write requests are refused and ambiguous
ROAS/conversion/sales questions ask a clarification.

The curated AI test set passed 20/20 examples. That report is explicitly
in-sample; it is not independent evidence of hidden-question accuracy.

## M7: Executive recommendation

Do not present 3.75x attributed ROAS as guaranteed incremental return. The
incremental estimate is positive at 0.50x in its point estimate but uncertain
and includes zero. Keep spend caps while restaurant-level randomized holdouts
measure incremental contribution margin.

Use city and cuisine conversion rankings as hypotheses, not causal targeting
rules. Investigate Android 7.4.0 and monitor app funnel, payment, and crash
metrics before changing the product or ad program.

## Bonus

An anomaly-alert tab flags city-week GMV, order, or session changes of at least
15% from a trailing eight-week median with a robust z-score magnitude of at least
3. It identifies Kolkata week 21 as a GMV and order anomaly. It is a triage
signal, not a causal result.

## Evaluation checklist

| Checklist area | Points | Status |
|---|---:|---|
| Modelling and tests | 12 | Complete |
| 15 questions | 15 | Complete |
| Incrementality | 20 | Complete, with documented uncertainty |
| Week-21 root cause | 15 | Complete diagnostic lead and size |
| Dashboards | 10 | Complete |
| AI analyst | 18 | Implemented and safety-tested; hidden accuracy not claimable |
| Executive readout | 10 | Complete |
| Bonus | +30 | One bonus feature implemented |

## Public links

- Repository: https://github.com/sunilchikkem/tomato-boost-genai-analytics
- Executive PDF: https://github.com/sunilchikkem/tomato-boost-genai-analytics/raw/main/outputs/executive_readout.pdf
- CFO memo and 12-question PDF: https://github.com/sunilchikkem/tomato-boost-genai-analytics/raw/main/outputs/CFO_Memo_and_12_Business_Questions.pdf
- Streamlit dashboard: https://tomato-boost-genai-analytics-kysmhrdjtmbfzm7clsvwe6.streamlit.app/
