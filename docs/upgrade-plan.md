# ATLAS — ten upgrades: plan

Each upgrade lists why it matters, the steps, and how it is verified. Logic changes are test-first
(failing test → implementation → full suite green). UI changes are verified by driving the running app
in a browser and inspecting screenshots. One commit per upgrade.

| # | Upgrade | Area |
|---|---|---|
| 1 | Shareable links and recently viewed companies | Usability |
| 2 | Beta estimated from price history (regression with R², standard error) | Statistics |
| 3 | Piotroski F-score and Altman Z-score, component by component | Analysis |
| 4 | Reverse DCF and bear / base / bull scenarios | Valuation |
| 5 | Trailing-twelve-month (TTM) figures from 10-Qs | Data freshness |
| 6 | Share-price chart with filing events and relative performance | Visual / data |
| 7 | Excel model export with live formulas | Output |
| 8 | Parallel, rate-limited data loading | Performance |
| 9 | Built-in glossary and page guides | Learnability |
| 10 | Visual refresh: KPI tiles with sparklines and deltas, colour system, Overview dashboard | Aesthetics |

---

## 1. Shareable links and recently viewed companies
**Why.** Refreshing the browser loses the active company, and you can't send someone a link to
"NIKE's valuation page". Switching between companies you're comparing means retyping them.

1. `state.set_ticker` writes `?ticker=XXX` to the URL (`st.query_params`); on startup a valid `?ticker=`
   becomes the active company. Invalid tickers show the normal "not found" message.
2. Keep a recently viewed list (last 6, newest first, de-duplicated) in session state. The pure
   list-update function lives in `atlas/services/history.py`.
3. Sidebar: show recently viewed companies as one-click buttons under the company selector.
4. Test: unit tests for the recent-list function; browser test that `/?ticker=KO` opens Coca-Cola and
   survives a reload.

## 2. Beta from price history
**Why.** Yahoo blocks the endpoint that supplies beta, so every WACC uses an assumed beta of 1.0.
A regression on prices ATLAS can already fetch gives a real, explainable estimate.

1. `atlas/analysis/beta.py`: `estimate_beta(stock, benchmark, freq="M", years=5)` → slope, R²,
   standard error, observations, window, plus Blume-adjusted beta (0.67·raw + 0.33).
   Requires ≥ 24 monthly observations, otherwise returns None with a reason.
2. Research load: when the vendor beta is missing, estimate against SPY (market data permitting).
3. WACC rationale states which beta was used and its R² / standard error; Valuation shows a
   "Beta estimate" panel.
4. Tests: synthetic series with a known beta (y = 1.5·x + noise) recovers ~1.5; too-short history → None;
   Blume adjustment arithmetic.

## 3. Piotroski F-score and Altman Z-score
**Why.** Two of the most widely used academic screens for financial strength and distress. Both have
published, documented methodologies, which makes them legitimate scores (unlike the v1 blended score).

1. `atlas/analysis/scores.py`: Piotroski's nine binary tests (profitability, leverage/liquidity,
   operating efficiency), each returning pass / fail / n/a with the two values compared. The score is
   reported as "passed / assessable" so missing data is never counted as a fail.
2. Altman Z (original manufacturing formula; Z″ for non-manufacturers) with each component's value and
   weighted contribution, zones (safe / grey / distress), and "not applicable" for financial firms.
   Market value of equity comes from the market snapshot; without a price, Z is not computed (Z″ uses book equity).
3. UI: a "Financial strength scores" section on Risk Intelligence with component tables and the
   methodology cited. Also included in the research report.
4. Tests: hand-built fundamentals where every Piotroski test is known; Altman Z arithmetic against a
   worked example; financial firm → not applicable.

## 4. Reverse DCF and scenarios
**Why.** "What growth is the market pricing in?" is often more useful than a point estimate, and a
single base case hides the range of outcomes.

1. `dcf.implied_growth(assumptions, price)`: bisection on year-1 revenue growth (fading to terminal as
   today) until value per share equals the price; bounded −30% to +60%; reports "not solvable" outside.
2. `dcf.scenarios(base)`: bear / base / bull from documented shifts (growth −/+ 3pp, EBITDA margin −/+ 2pp,
   WACC +/− 0.5pp) and a user-editable probability weighting.
3. UI: two new blocks on the DCF tab, "What the price implies" and "Scenarios", with a range bar.
4. Tests: implied growth reproduces the price within $0.01; monotonicity; scenario ordering bear < base < bull.

## 5. TTM figures
**Why.** Annual figures are up to a year stale. A December company in November is being analysed on
data that is eleven months old.

1. `atlas/core/ttm.py`: TTM for flow items = latest FY + current YTD − prior-year YTD, using 10-Q
   facts whose duration starts at the fiscal-year start. Balance-sheet items take the latest 10-Q
   instant. Only built when the latest 10-Q is newer than the latest 10-K. Each TTM fact is calculated
   and carries its formula and the three inputs' filings.
2. Show a "TTM" column in the income statement and cash-flow tables, and TTM-based EV/EBITDA and P/E on
   the trading-multiples tab next to the annual ones.
3. Tests: synthetic FY + YTD facts give the expected TTM; no 10-Q after the 10-K → no TTM; mismatched
   YTD lengths → no TTM.

## 6. Price chart with filing events
**Why.** Fundamentals without the share price lack context; seeing price reactions to 10-K / 8-K
filings is how analysts connect the two.

1. Company Research: a 5-year adjusted-price chart with SPY rebased to the same start, and markers for
   10-K, 10-Q and material 8-K filing dates (hover shows the form and items).
2. Period returns table (1M / 6M / 1Y / 3Y / 5Y, annualised where > 1Y) for the stock and SPY.
3. Degrades to an explanatory message when market data is unavailable.
4. Tests: period-return helper on synthetic prices; browser check that the chart renders.

## 7. Excel model export
**Why.** Analysts finish their work in Excel. A spreadsheet whose DCF recalculates when inputs change
is far more useful than a static PDF.

1. `atlas/reports/excel.py` (openpyxl): sheets for Income statement, Balance sheet, Cash flow (values,
   with a source note), Ratios, and a DCF sheet whose projections, PVs, terminal value, EV, equity value
   and per-share value are Excel formulas referencing an Inputs block.
2. Download button on Valuation and Research Reports.
3. Tests: workbook opens; DCF cells contain formulas; evaluating the formulas in Python (re-implementing the
   same cell logic) matches `run_dcf` to the cent; the formula cells reference the input cells.

## 8. Parallel, rate-limited loading
**Why.** Building comps or loading a 10-company watchlist fetches companies one after another; the
SEC allows ~8 requests/second and the client already rate-limits, so parallel fetches are safe.

1. `services/batch.py`: `load_many(tickers, loader, workers=6)` with a thread pool, per-ticker error
   capture, and order preserved.
2. Use it in comps, the watchlist and the point-in-time screen.
3. Confirm the rate limiter is thread-safe (lock) and add a test that concurrent callers never exceed the
   configured rate.
4. Measure before / after on a cold cache for comps with 6 peers.

## 9. Glossary and page guides
**Why.** The app is dense. A newcomer meets "ROIC", "NWC/Δrevenue" or "Z″" with no explanation in reach.

1. `atlas/ui/glossary.py`: one source of truth for definitions (ratios from `METRICS`, plus terms
   such as EV, WACC, TTM, terminal value, beta, F-score).
2. A "Glossary" page (searchable), and a collapsible "How to read this page" guide at the top of each
   analysis page.
3. Ratio tables get hover definitions from the same source.
4. Browser check: glossary search works; guides render on each page.

## 10. Visual refresh
**Why.** The interface is clean but flat: numbers sit in identical boxes with no sense of direction
or history, and the Overview reads like documentation rather than a dashboard.

1. Follow the dataviz skill's colour method: validated categorical and diverging palettes, consistent
   semantic colours for positive / negative / neutral, chart typography.
2. KPI tiles gain an inline sparkline (last 8 years) and a YoY delta chip coloured by whether the move is
   good for that metric (higher_is_better).
3. Overview becomes a dashboard: company header, KPI tiles with sparklines, trend highlights, a
   revenue/margin chart, top risks and the valuation snapshot, with module descriptions moved to a footer.
4. Polish: tighter vertical rhythm, consistent section headers, table zebra rows, hover states, focus
   outlines.
5. Verified by screenshots before and after at the same viewport.
