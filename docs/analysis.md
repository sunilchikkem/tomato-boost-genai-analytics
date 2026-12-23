# Analysis notes

## Findings

### What Boost's 3x claim measures

The data supports a **3.75x** sales-style result under the declared convention: net GMV from delivered orders attributed to the latest eligible same-customer/same-restaurant click in the preceding seven days, divided by valid paid-click spend. There are 50,726 such delivered orders and INR 29.11M attributed revenue on INR 7.77M valid click spend. This is a useful attribution report, not a counterfactual. It may include orders customers would have made without Boost.

### Incrementality

The first four rollout cities (Bengaluru, Chennai, Hyderabad, Pune) are treated beginning 1 June 2026 (analysis week 9). The other five cities are controls only through week 16; they launch in week 17. The analysis uses the balanced 9-city panel for weeks 1-16: weeks 1-8 are pre-treatment and weeks 9-16 are post-treatment. The estimator is the equal-city-weighted difference between each group's mean post-minus-pre change. On this balanced panel, this is equivalent to the two-way fixed-effects difference-in-differences coefficient for a treated-city x post-period indicator. The estimand is a city-level rollout effect, not an advertiser-level treatment effect.

Uncertainty uses a stratified cluster bootstrap: sample four treated cities and five control cities with replacement within their respective groups, recompute the estimate, and take the 2.5th and 97.5th percentiles with linear interpolation. The bootstrap uses 10,000 replicates and seed `20261222`. Estimates over the 32 treated city-weeks are the per-city-week effect multiplied by 4 x 8; the interval is scaled the same way. Incremental ROAS divides the scaled GMV interval by fixed valid click spend in the treatment period.

| Outcome | Difference-in-differences per treated city-week (95% CI) | Total estimate across 32 treated city-weeks (95% CI) |
|---|---:|---:|
| Delivered orders | +59.1 (+7.4 to +107.2) | +1,891 (+237 to +3,431) |
| Delivered net GMV | +INR 29,893 (-INR 4,437 to +INR 64,889) | +INR 956,562 (-INR 141,991 to +INR 2,076,449) |
| Sessions | +453.5 (+130.1 to +765.1) | +14,511 (+4,164 to +24,482) |

This corresponds to **0.50x incremental ROAS** (95% interval **-0.07x to 1.09x**) on INR 1,904,664 treatment-period spend. The same-period 7-day attributed ROAS is **3.55x**; it is a naive attribution comparison, not a causal return estimate.

Parallel trends are assessed by comparing the average city-specific linear slopes over the eight pre-treatment weeks. The treated-minus-control slope differences and 95% city-bootstrap intervals are: delivered orders +1.48 per week (-6.81 to +10.47), net GMV +INR 2,754 per week (-INR 2,642 to +INR 7,665), and sessions -18.44 per week (-62.08 to +34.88). Each interval includes zero, so the analysis does not detect a differential linear pre-trend; this does not prove parallel trends. Only nine city clusters are available, and resampling four treated and five control cities makes the intervals fragile. The rollout was not randomized, and the city-level estimate does not isolate concurrent city-specific shocks. Treat the estimate as directional, not a billing guarantee.

Reproduce the estimates and intervals from the read-only warehouse with `python -m src.analytics.analyze_incrementality`; the script, seed, bootstrap settings, input SQL, and results are recorded in `outputs/incrementality.json`.

### Week-21 Kolkata decline

The analysis defines week 1 as 6-12 April (Monday-Sunday); therefore week 20 is 17-23 August and week 21 is 24-30 August.

Kolkata's delivered net GMV moved from INR 1,886,167 to INR 1,495,020: **-INR 391,147 (-20.7%)**. Sessions declined 1.4%, delivered orders declined 19.1%, and average delivered order value declined 2.0%. GMV is decomposed as sessions x (delivered orders / sessions) x (delivered GMV / delivered orders). Using a sequential decomposition that applies the traffic change first, then the orders-per-session change, then order value, the effects are **-INR 27,049 traffic**, **-INR 333,940 conversion**, and **-INR 30,158 order value**; together they reconcile to the observed -INR 391,147.

The concentrated segment anomaly is Android 7.4.0: 710 delivered orders from 7,606 sessions (9.3% orders/session), compared with 349/2,032 (17.2%) for Android 7.4.1 in Kolkata in the same week. Applying the aggregate 7.4.1 rate to 7.4.0 sessions implies 596 fewer orders; valuing those at the 7.4.0 average delivered order value implies **INR 333,849**, about **85.4%** of the observed dip. This is a segment counterfactual, not a causal estimate. Rainfall increased from 13.0 to 34.4 mm/day at the same time. Because sessions are aggregated and the version comparison is confounded with user mix and release timing, the app-version finding is a strong diagnostic lead, not causal proof. Check app funnel and release logs, then validate with a controlled rollout.

All-India delivered GMV rose from INR 17,169,724 in week 20 to INR 17,270,468 in week 21 (+0.59%); city aggregation would hide Kolkata's incident.

Reproduce the city decomposition and app-version segment analysis from the warehouse with `python -m src.analytics.analyze_week21_root_cause`; the SQL and results are recorded in `outputs/week21_root_cause.json`.

## Data integrity and interpretation

There are 1,200 repeated order IDs. After canonicalizing city aliases, 1,197 repeated rows are identical; three pairs differ only because one copy has no customer ID, so the load keeps the known customer ID. Any other conflict fails the build. There are also 368 clicks before their campaign start dates (INR 3,560.54), excluded from click/spend/attribution metrics. The `fact_orders` grain is one unique order attempt after this deterministic correction.

Boost restaurants are self-selected. Their post-launch average order value (INR 575.58) is only descriptively compared with non-advertisers (INR 567.69); this difference is not an ad effect. Cuisine-level conversion and CTR rankings are also descriptive and should be validated with experiments before targeting or pricing decisions.

## Recommendation

Do not set a blanket CPC increase or sell the 3.75x attributed figure as incremental return. Keep spend caps while measuring restaurant-level randomized holdouts; price from incremental contribution margin and require the lower confidence bound to clear the commercial hurdle. Use city/cuisine conversion as a hypothesis generator, not causal evidence. Independently investigate Android 7.4.0 and add app-version funnel alerts before attributing the Kolkata change to ads or demand.
