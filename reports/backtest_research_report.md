# Backtest Research Report

## Research question
Do simple, rule-based financial red flags constructed only from information available 
at fiscal year t associate with worse financial outcomes at t+1 in a multi-sector US sample?

## Dataset
- Tickers requested: 56
- Tickers loaded: 50
- Panel rows (ticker × year with forward outcome): 100
- Period coverage (period keys present): 2023-07-29 → 2025-05-31
- Sectors (unique tickers): {'Communications': 2, 'Consumer Discretionary': 4, 'Consumer Staples': 6, 'Energy': 2, 'Financials': 4, 'Healthcare': 8, 'Industrials': 8, 'Materials': 3, 'Real Estate': 2, 'Technology': 11}
- Size tiers: {'large': 30, 'mega': 7, 'mid': 13}

## Universe selection
US-listed; diversified sectors; mega/large/mid; chosen for XBRL availability — NOT for backtest outcome.

**Survivorship:** Universe is defined from currently traded tickers. Delisted and bankrupt firms are largely absent.

## Methodology
- No look-ahead: features at t only; dependent variables from t+1 only.
- Thresholds fixed in HYPOTHESIS_CONFIG prior to evaluating this sample.
- Statistics: cohort means/medians, Cohen's d, approximate 95% CI for mean difference.
- Industry adjustment: inventory gap ranked within sector-year when ≥3 peers.
- 'Supported' = directional difference with minimum cohort sizes — **not** a formal p<0.05 claim.

## Hypotheses and results

### inventory_overgrowth_vs_next_margin — **INSUFFICIENT N**
Inventory growth − revenue growth >10pp OR sector-year gap ≥75th percentile associates with lower operating-margin change at t+1.
- Threshold: `gap>0.1 OR sector_pct>=0.75`
- n_obs=0, flagged=0, control=0
- Insufficient data (flagged n=0, control n=0).
- Methodology: Absolute gap and/or industry-relative rank; outcome=Δ operating margin t→t+1.

### weak_fcf_conversion_vs_next_growth — **INSUFFICIENT N**
FCF/OpInc <30% at t vs ≥50% control → lower revenue growth at t+1.
- Threshold: `flag<0.3; control>=0.5`
- n_obs=32, flagged=1, control=31
- Mean outcome flagged=-1.27% (n=1); control=7.34% (n=31); Δmean=-8.61%; median flagged=-1.27%, control=6.99%; d=n/a; 95% CI n/a.
- Methodology: Conversion = FCF/|OpInc| from statement series; outcome=revenue growth t→t+1.

### high_leverage_vs_next_fcf_conversion — **INSUFFICIENT N**
Debt/Revenue >0.5 at t vs ≤0.2 control → weaker FCF conversion at t+1.
- Threshold: `flag>0.5; control<=0.2`
- n_obs=6, flagged=4, control=2
- Mean outcome flagged=99.53% (n=4); control=85.92% (n=2); Δmean=13.60%; median flagged=101.27%, control=85.92%; Cohen's d=0.68; 95% CI diff [-39.22%, 66.43%].
- Methodology: Leverage proxy=total debt/revenue (EBITDA series often sparse).

### multi_flag_vs_next_growth — **INSUFFICIENT N**
Both inventory overgrowth AND weak FCF conversion at t → weaker next growth.
- Threshold: `inv_gap>0.1 AND fcf_conv<0.3`
- n_obs=31, flagged=0, control=31
- Insufficient data (flagged n=0, control n=31).
- Methodology: Intersection of two stress rules; control has neither and measurable FCF conv.

## Baselines
- **unconditional_next_revenue_growth**: Mean=5.68%; median=5.25% (n=100)
- **prior_growth_vs_next_growth_corr**: corr=0.249 (n=50)
- **stress_count_ge2_vs_0**: insufficient (n=80)

## What worked / what failed
No hypothesis met directional support with required cohort sizes.
Insufficient sample: inventory_overgrowth_vs_next_margin, weak_fcf_conversion_vs_next_growth, high_leverage_vs_next_fcf_conversion, multi_flag_vs_next_growth

## Limitations and biases
- Survivorship bias: universe is currently traded names; delisted/bankrupt firms mostly absent.
- XBRL tag quality varies; missing Capex/D&A/debt reduces usable rows.
- Fiscal-year granularity only; intra-year stress may be missed.
- Financials (banks) have different balance-sheet economics — leverage proxy is crude.
- No full industry fixed-effects regression; industry adjustment is rank-based only for inventory.
- Small samples → wide CIs; 'supported' means directional cohort difference with min n, not p<0.05.
- Association does not establish causation.

## Conclusions
This study estimates **associations**, not causal effects. Results should not be used as trading signals. Where samples are small or CIs cross zero, evidence is weak even if directionally aligned.

## Future research
- Expand to delisted firms to reduce survivorship bias.
- Quarterly panels and richer interest-coverage series.
- Formal regressions with industry and size fixed effects.
- Pre-registered holdout period for threshold validation.