# Analysis notes

## Findings

### What Boost's 3x claim measures

The data supports a **3.75x** sales-style result under the declared convention: net GMV from delivered orders attributed to the latest eligible same-customer/same-restaurant click in the preceding seven days, divided by valid paid-click spend. There are 50,726 such delivered orders and INR 29.11M attributed revenue on INR 7.77M valid click spend. This is a useful attribution report, not a counterfactual. It may include orders customers would have made without Boost.

### Incrementality

The first four rollout cities (Bengaluru, Chennai, Hyderabad, Pune) are treated beginning 1 June 2026 (analysis week 9). The other five cities are controls only through week 16; they launch in week 17. We use a balanced city-week panel, weeks 1-8 pre and 9-16 post, with city and week fixed effects. The main estimand is the mean change in delivered net GMV per treated city-week relative to control cities' mean change. We scale this estimate over 4 cities x 8 weeks and divide by valid click spend in the same treatment group and period.

| Outcome | Difference-in-differences per treated city-week | 95% stratified city-bootstrap interval |
|---|---:|---:|
| Delivered orders | +59.1 | +8.7 to +106.4 |
| Delivered net GMV | +INR 29,893 | -INR 4,194 to +INR 63,953 |
| Sessions | +453.5 | +132.3 to +757.4 |

This corresponds to approximately **INR 956,562** estimated incremental net GMV and **0.50x incremental ROAS** (95% interval **-0.07x to 1.07x**). The same-period 7-day attributed ROAS for the early-city treatment window is **3.55x**.

Pre-treatment slope differences (treated minus control city slope) are +1.48 delivered orders, +INR 2,754 net GMV, and -18.4 sessions per city-week. Each stratified city-bootstrap 95% interval includes zero. This means the analysis does not detect a differential linear pre-trend; it does not prove parallel trends. Only nine city clusters are available, and resampling four treated and five control cities produces fragile intervals. Rollout timing was not randomized, and the city-level effect includes organic demand and other contemporaneous city changes. Treat the estimate as directional, not a billing guarantee.

### Week-21 Kolkata decline

The analysis defines week 1 as 6-12 April (Monday-Sunday); therefore week 20 is 17-23 August and week 21 is 24-30 August.

Kolkata's delivered net GMV moved from INR 1,886,167 to INR 1,495,020: **-INR 391,147 (-20.7%)**. Sessions declined 1.4%, delivered orders declined 19.1%, and average delivered order value declined 2.0%. A sequential decomposition assigns approximately -INR 27K to traffic, -INR 334K to the orders-per-session change, and -INR 30K to order value.

The concentrated segment anomaly is Android 7.4.0: 710 delivered orders from 7,606 sessions (9.3% orders/session), compared with 349/2,032 (17.2%) for Android 7.4.1 in Kolkata in the same week. Applying the aggregate 7.4.1 rate to 7.4.0 sessions implies about 596 fewer orders and INR 334K in potential GMV, roughly 85% of the observed dip. Rainfall increased from 13.0 to 34.4 mm/day at the same time. Because sessions are aggregated and the new version is confounded with user mix and release timing, this is a strong diagnostic lead, not causal proof. Check the app funnel and release logs, and validate with a controlled rollout.

All-India delivered GMV rose from INR 17,169,724 in week 20 to INR 17,270,468 in week 21 (+0.59%); city aggregation would hide Kolkata's incident.

## Data integrity and interpretation

There are 1,200 repeated order IDs. After canonicalizing city aliases, 1,197 repeated rows are identical; three pairs differ only because one copy has no customer ID, so the load keeps the known customer ID. Any other conflict fails the build. There are also 368 clicks before their campaign start dates (INR 3,560.54), excluded from click/spend/attribution metrics. The `fact_orders` grain is one unique order attempt after this deterministic correction.

Boost restaurants are self-selected. Their post-launch average order value (INR 575.58) is only descriptively compared with non-advertisers (INR 567.69); this difference is not an ad effect. Cuisine-level conversion and CTR rankings are also descriptive and should be validated with experiments before targeting or pricing decisions.

## Recommendation

Do not set a blanket CPC increase or sell the 3.75x attributed figure as incremental return. Keep spend caps while measuring restaurant-level randomized holdouts; price from incremental contribution margin and require the lower confidence bound to clear the commercial hurdle. Use city/cuisine conversion as a hypothesis generator, not causal evidence. Independently investigate Android 7.4.0 and add app-version funnel alerts before attributing the Kolkata change to ads or demand.
