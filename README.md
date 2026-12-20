# ATLAS — Investment Research Platform

ATLAS turns a company's SEC filings into a sourced first-pass research pack: standardised statements,
ratio and trend analysis, a structured due-diligence report, DCF and comparable-company valuation, a risk
register, watchlist monitoring, backtesting and an exportable research report.

The rule behind the design: **every number can be traced.** Each figure is one of:

| Kind | Meaning | Shown as |
|---|---|---|
| **Reported** | An XBRL fact from a 10-K/20-F/40-F, with concept, period, form, filing date and accession number | plain; hover for citation |
| **Calculated** | ATLAS arithmetic on reported facts, with the formula and inputs | `†` / `CALC` tag |
| **Market** | Price / shares / beta from the market-data provider, time-stamped | `MARKET` tag |
| **User** | A value you typed in (e.g. a manual share price) | `USER` tag |
| **Assumption** | A forecast input (DCF growth, WACC …), always editable and explained | `ASSUMPTION` tag |

Missing data stays missing. Nothing is estimated, back-filled or substituted silently, and where ATLAS
derives a fallback (for example an EBIT proxy when a company does not tag operating income) the fallback is
labelled and a data note explains it.

> ATLAS is a research tool. It is not investment advice, and simulated or backtested performance is not
> actual investment performance.

---

## Quick start

Python 3.11+.

```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                 # set EDGAR_IDENTITY to your name + email (SEC policy)
./run_app.sh                         # or: streamlit run atlas/ui/app.py
```

Open http://localhost:8501, then click **Load demonstration company (NKE)** or search any SEC-registered
listed company by name or ticker in the sidebar.

Run the tests (no network needed; they use synthetic SEC-shaped data):

```bash
python -m pytest -q
```

### Configuration (`.env`)

| Variable | Required | Purpose |
|---|---|---|
| `EDGAR_IDENTITY` | Yes (SEC policy) | Name + email sent as the SEC User-Agent. A placeholder is used if unset, with a warning. |
| `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` | No | Enables AI-assisted synthesis in Due Diligence. Anthropic is preferred if both are set. |
| `ATLAS_ANTHROPIC_MODEL` / `ATLAS_OPENAI_MODEL` | No | Override the model used (Anthropic default `claude-opus-5-5`, called through the official SDK at low effort, with Anthropic's server-side fallback if a request is declined). |
| `ATLAS_MARKET_DATA` | No | `0` disables Yahoo Finance; prices can then be entered by hand. |
| `ATLAS_CACHE_DIR`, `ATLAS_USER_DIR` | No | Cache and watchlist locations (default `data/cache`, `data/user`; both git-ignored). |
| `ATLAS_SEC_MAX_RPS` | No | SEC request rate cap (default 8/s; SEC's limit is 10/s). |
| `ATLAS_PUBLIC` | No | `1` for a shared deployment: watchlists live in each browser session (with download/restore) instead of a shared file, and AI synthesis is off unless `ATLAS_PUBLIC_LLM=1`. Detected automatically on Streamlit Community Cloud. |
| `ATLAS_PUBLIC_LLM`, `ATLAS_LLM_REPORTS_PER_SESSION` | No | Allow AI synthesis on a public deployment, capped per browser session (default 3). |
| `ATLAS_CACHE_MAX_MB` | No | Disk budget for the SEC/market cache (default 2000 MB); oldest files are pruned first. |

Keys are read only from the environment, never logged and never sent to the browser.

---

## Demonstration company: NIKE, Inc. (NKE)

The demo uses **real, live data** for NIKE from SEC EDGAR — nothing in the repository is hard-coded.
Market data (price, market cap, beta) comes from Yahoo Finance when reachable; when it is not, every
market-dependent figure shows "—" until you enter a share price, which is then labelled `USER`.
Nothing about NIKE is illustrative or invented. Things worth seeing in the demo:

* **Company Research**: NIKE does not tag an operating-income line in XBRL. ATLAS derives an EBIT proxy
  from pre-tax income and net interest, labels it calculated, and records a data note.
* **Company Research → Revenue composition**: segment and product revenue parsed from the 10-K's XBRL
  instance; slices are only shown when they add back to consolidated revenue.
* **Risk Intelligence**: customer concentration (29% of US sales from the three largest US customers) is
  pulled from the 10-K text with the excerpt shown. The register explains that this percentage refers to a
  region, not to total revenue.
* **Valuation**: DCF defaults are derived from NIKE's own history, with the rationale shown for each input.

---

## Modules

| Page | What it does |
|---|---|
| **Overview** | Dashboard for the active company: eight headline figures with 8-year sparklines and year-on-year change chips, revenue and margin charts, trend highlights, top risks and a valuation snapshot (default DCF, multiples, Piotroski F-score, Altman Z). Modules, principles and data sources sit in an expander. |
| **Company Research** | Profile (SIC sector, exchange, fiscal year, auditor), key reported figures with citations, revenue composition, five-year price chart against SPY with 10-K / 10-Q / material 8-K markers and 1M–5Y returns, recent filings, data notes. |
| **Financial Analysis** | Income statement, balance sheet and cash flow (up to 15 fiscal years) plus a shaded **TTM** column built from 10-Qs (latest FY + current YTD − prior YTD; an equivalent 10-Q concept is used only when its annual value matches the 10-K's, and every blank cell says why on hover); 24 ratios in 7 groups with formulas; trend classification (least-squares slope against a noise band) and written interpretations; charts. |
| **Due Diligence** | 12-section report (business model → overall considerations). Each statement is typed as Fact, Calculation, Interpretation, Assumption or AI synthesis, with sources and explicit gaps. |
| **Valuation** | DCF: editable 5–10 year projection, CAPM WACC builder or direct input, mid-year convention, WACC × g sensitivity, EV-to-equity bridge, assumption rationale. Comps: peers by SIC and revenue proximity (editable), EV/Revenue, EV/EBITDA, P/E, implied values, premium/discount explanation. Trading multiples on fiscal-year and TTM figures. The DCF can start from the latest fiscal year or the last twelve months (TTM revenue and the latest 10-Q balance sheet; rates stay historical averages). Beta comes from ATLAS's own regression on five years of monthly returns versus SPY (Blume-adjusted, R² and standard error shown), so the default WACC doesn't depend on Yahoo's beta endpoint; Yahoo's beta is shown alongside as a cross-check with the date it was retrieved. A reverse DCF solves for the growth the current price implies, and Bear / Base / Bull scenarios with your own weights give a value range. **Reasonableness checks** flag outputs that need a second look (value more than 50% from the price, implied exit multiple outside ×1.5 of today's EV/EBITDA, WACC within 3pp of terminal growth, negative equity value, financial companies) without changing the numbers; a beta regression with R² under 0.10 is marked as a weak fit. **Download Excel model**: statements, ratios and the DCF as live formulas. |
| **Risk Intelligence** | Rule-based register: leverage, coverage, losses, margin decline, cash conversion, liquidity, working-capital anomalies, dilution, goodwill, customer concentration, going concern / material weakness, governance events from 8-Ks, and topics disclosed in the 10-K. Each risk has severity, evidence, implications and follow-up questions. Thresholds are documented on the Methodology tab. No composite score. **Financial strength scores**: Piotroski F-score (each of the 9 tests shown with its inputs; untestable ones are counted as not assessable) and Altman Z / Z″ (components, zones, and not applicable to financial firms). For companies with a captive finance arm, a second Altman score removes the arm's finance receivables and leased equipment (read from the 10-K's XBRL, including GM-style segment columns) and an equal amount of liabilities. |
| **Portfolio** | Watchlist with tracked metrics, sector grouping, multi-company comparison, **mandate screen** (Growth / Quality / Value / PE / Defensive thresholds; pass / fail / n/a, no weighted score), change detection (new filings, restatements, metric moves) and hypothetical weights for backtesting. The watchlist can be downloaded as JSON and restored (validated on upload). |
| **Backtesting** | Portfolio backtest (drift between rebalances, turnover-based costs, benchmark, CAGR, vol, Sharpe, Sortino, max drawdown, beta, alpha, tracking error, information ratio); point-in-time fundamental screen; signal study (permutation tests); methodology and limitations. |
| **Research Reports** | Executive summary, business overview, industry and comps, financial analysis, key ratios, valuation, thesis, bull and bear cases, key risks, outstanding questions and sources. Exports to PDF, Markdown and an Excel model with live DCF formulas. |
| **Glossary** | 51 searchable definitions (metrics, valuation, scores, data terms) with formulas. Every page also has a "How to read this page" guide. |

Navigation: the active company is kept in the URL (`?ticker=NKE`), so a page can be bookmarked or shared,
and the sidebar lists recently viewed companies. Comps, backtests and watchlist additions load companies in
parallel (six workers).

### Accuracy safeguards

* **Period keying.** In companyfacts, `fy` is the fiscal year *of the filing*: one 10-K tags three years of
  income-statement data with the same `fy`. ATLAS keys every fact on its period end date and accepts only
  annual forms with 300–400-day durations.
* **Restatements and point-in-time data.** By default the latest filed value is used (reflecting
  restatements). Backtests and the signal study rebuild statements using only facts filed strictly before each
  decision date (`as_of`), or as originally reported (`vintage="first"`), to avoid look-ahead bias.
* **Total debt** is built from balance-sheet debt lines, excluding operating leases. Convertible notes count
  when they are the only long-term debt tagged (Cloudflare, Datadog, Zscaler), never on top of a long-term
  debt total. Partial figures (short-term borrowings only) are refused rather than shown as total debt. "Nil debt" is inferred only
  when a classified balance sheet is filed with no debt line at all, and is labelled as inferred.
* **Multi-class share counts.** When a company reports per-share data only by share class (Visa, Berkshire
  Hathaway), ATLAS reads the class figures from the 10-K's XBRL and uses the class whose shares × price matches
  the market capitalisation within 15%. If none matches, per-share figures stay blank and a data note says why.
* **10-K sections.** Business, Risk Factors and MD&A are found by Item headings, with a fallback to plain
  section titles when the Item-based split finds too little text (McDonald's, Intel), and bold inline risk
  headings are split onto their own lines (Ford).
* **EBITDA** is never set equal to EBIT when D&A is missing. **FCF** is never computed with capex assumed
  to be zero.
* **Multiples** are shown only for positive denominators. Comps statistics exclude multiples ≥ 100x.
* **AI output** is optional. The model receives only sourced statements; every sentence it returns must cite
  a source, and any sentence containing a number not present in those sources is dropped before display.
  AI text is always labelled as AI synthesis.

---

## Architecture

```
atlas/
├── config.py               Settings from environment (.env); no secrets in code
├── data/                   Provider layer (network I/O only)
│   ├── sec.py              SEC EDGAR client: ticker map, submissions, companyfacts, frames,
│   │                       SIC peer lists, filing documents. Rate-limited, retried, disk-cached.
│   ├── market.py           Yahoo Finance quotes / price history (optional) + CSV price upload
│   ├── xbrl_instance.py    Revenue composition + auditor from a filing's XBRL instance
│   └── cache.py            Atomic, TTL-based JSON disk cache
├── core/                   Pure data model and calculations (no I/O)
│   ├── concepts.py         Line-item → us-gaap concept priority lists; SIC → sector
│   ├── models.py           Fact (with provenance), FiscalPeriod, Fundamentals, DataNote
│   ├── fundamentals.py     companyfacts → standardised annual statements (+ derived items)
│   ├── metrics.py          24 ratio definitions, trend classification, commentary
│   └── fmt.py              Number formatting
├── analysis/               Domain logic on top of core
│   ├── market_snapshot.py  Market cap, EV, trading multiples
│   ├── dcf.py              DCF engine, WACC, sensitivity, history-based defaults
│   ├── comps.py            Peer discovery and comparable-company analysis
│   ├── risk.py             Rule-based risk register
│   ├── filing_text.py      10-K section parsing: business, risk factors, MD&A drivers, topics
│   ├── governance.py       8-K item codes, late filings, amendments, insider filings
│   ├── diligence.py        12-section due-diligence report builder
│   ├── mandates.py         Investment-mandate screen
│   ├── backtest.py         Backtest engine, statistics, point-in-time screen
│   ├── signal_study.py     Fundamental signal hypothesis tests
│   └── universe.py         Curated research universe by sector
├── services/               Orchestration and persistence
│   ├── research.py         load_company(): staged load (core required; market / text optional)
│   ├── llm.py              Optional grounded synthesis (Anthropic / OpenAI over HTTPS)
│   └── watchlist.py        JSON-backed watchlist with snapshots and change detection
├── reports/                research_report.py (content) and pdf.py (ReportLab rendering)
└── ui/                     Streamlit presentation only
    ├── app.py              Entry point and navigation
    ├── theme.py            Palette, CSS, Plotly template
    ├── components.py       Escaped HTML components (tables with provenance, KPI cards, tags)
    ├── charts.py           Plotly chart builders
    ├── state.py            Session state, cached loaders, sidebar
    └── views/              One module per page
```

The UI depends on `services` and `analysis`; `core` has no I/O and no UI imports, so calculations are
testable in isolation. Data flows one way: **SEC / market → Fundamentals (Facts) → metrics / analysis →
views and reports**, and provenance travels with each `Fact`.

**Data sources.** SEC EDGAR is the primary source (official JSON APIs: `company_tickers_exchange`,
`submissions`, `companyfacts`, `frames`, filing archives). Responses are cached on disk (ticker map 24h,
submissions and companyfacts 12h, frames and SIC lists 7 days, filing documents 30 days). If SEC is
unreachable, the last cached copy is served. Yahoo Finance via
`yfinance` is the only market-data source. It is unofficial and can be rate-limited, so every
market-dependent feature degrades to "unavailable" plus manual price entry, and never to zero.

---

## Known limitations

* **Ticker lookup** is exact (or a company name matched word for word). A renamed or delisted ticker (e.g. SQ,
  now XYZ) is refused with suggestions rather than matched to a similar-looking company.
* **Non-USD reporters** (e.g. Alibaba, NIO, which report in RMB) tag only US-dollar convenience translations
  that ATLAS can read. Those figures are shown with a warning, and totals such as debt are not built from them.
* **Coverage**: US SEC filers only. Foreign private issuers filing IFRS 20-F/40-F are only partly covered,
  because the concept map is us-gaap. Banks and insurers get statements and returns, but leverage, EBITDA and
  working-capital metrics are suppressed as not meaningful.
* **Successor registrants.** When a company re-registers under a new CIK (e.g. a new holding company, filed
  as an 8-K12B) and has not yet filed a 10-K, ATLAS uses the predecessor's filings for annual history and
  says so in the data notes. The predecessor is found from the successor's accession prefixes and must file
  10-Ks under a matching name.
* **XBRL tagging varies.** Company-specific extension concepts are not mapped, so some items show as
  unavailable even though they appear in the filing. Data notes flag the gaps ATLAS can detect.
* **TTM coverage.** Items a company discloses only in its 10-K (e.g. the domestic/foreign pre-tax split, often
  R&D or depreciation) have no TTM figure; the cell's tooltip says so. Backtests use fiscal-year data only.
* **Yahoo's beta** needs a session token Yahoo often refuses (HTTP 401/429), especially from cloud or shared
  networks. It is only a cross-check: ATLAS keeps the last value retrieved (up to 30 days, dated) and waits 10
  minutes after a refusal before asking again.
* **Altman Z excluding a finance arm.** When the 10-K's XBRL tags a separate industrial balance-sheet column
  (e.g. PACCAR's Truck, Parts and Other), ATLAS scores that column as reported. That covers assets, liabilities,
  the current split, revenue and pre-tax income; retained earnings and market value stay whole-company. Otherwise
  the score is an approximation: it assumes the loan book is funded with matched debt and leaves the arm's income
  in EBIT and sales. It applies when finance receivables are at least 10% of assets. Deere's finance arm is
  detected, but Deere tags neither a consolidated nor an industrial current/non-current split. Working capital is
  one of Altman's five inputs, so no Deere score is shown rather than one built on an invented split.
* **Market data is unofficial** (Yahoo Finance) and unavailable in some networks. Quotes and price history
  are tested live; when Yahoo is unreachable, prices can be entered by hand and backtests accept uploaded CSVs.
* **DCF defaults are mechanical.** Growth, margins and reinvestment come from historical averages. For
  utilities, telecoms, insurers, high-growth and loss-making companies the default output is often far from
  the price; the reasonableness checks flag these cases, and the inputs are meant to be edited.
* **Peers** come from SIC codes and revenue proximity. SIC is coarse, so review and edit the peer set.
* **Backtests**: survivorship bias (today's ticker list), no dividends beyond what adjusted prices include,
  no taxes, a simple linear cost model, and fundamental data filed with lags that vary by company. See
  Backtesting → Methodology.
* **Text analysis** of 10-Ks is rule-based (section parsing and keyword patterns). It surfaces excerpts
  for a human to read; it does not judge them.
* **Not real-time.** The watchlist detects changes when you refresh; there are no alerts.

## Next phase

1. **Quarterly statements** from 10-Qs (TTM and a TTM-based DCF are done).
2. **IFRS concept map** for 20-F/40-F filers.
3. **Licensed market data** (e.g. a paid quotes/fundamentals API) behind the existing `market.py` interface.
4. **Segment-level analysis**: margin by segment and geographic mix over time from XBRL dimensions.
5. **Scheduled monitoring**: a background job that refreshes the watchlist and emails a filing/metric
   digest.
6. **Multi-user deployment**: authentication, per-user watchlists in a database, and shared research notes
   (public mode already isolates each visitor's watchlist in their browser session).
7. **Comps in the Excel export** (the DCF export with live formulas is done).

---

## Migration from v1 (Due Diligence Engine)

ATLAS replaces the v1 `src/` package (still available in git history). Where the v1 modules went:

| v1 | ATLAS |
|---|---|
| `edgar_client.py` (edgartools, fuzzy label matching) | `data/sec.py` + `core/concepts.py` + `core/fundamentals.py` (official SEC JSON; exact concept mapping by period end date) |
| `analysis/financials.py` | `core/metrics.py` |
| `analysis/valuation.py` | `analysis/market_snapshot.py`, `analysis/dcf.py` |
| `analysis/red_flags.py`, `questions.py` | `analysis/risk.py` (evidence + follow-up questions per risk) |
| `analysis/screening.py` (mandate presets) | `analysis/mandates.py` → Portfolio → Mandate screen |
| `analysis/scoring.py` (0–10 investment / risk scores) | **Removed.** The blended scores had no documented methodology; risks are now explicit with stated thresholds. |
| `analysis/peers.py` | `analysis/comps.py` |
| `analysis/backtest.py` (hypothesis suite) | `analysis/signal_study.py` (point-in-time, "as originally reported" data) |
| `analysis/universe.py` | `analysis/universe.py` |
| `analysis/changes.py`, `data/db.py` | `services/watchlist.py` (snapshots + diffs) |
| `extractor.py` (LLM extraction) | `analysis/filing_text.py` (deterministic) + `services/llm.py` (optional, citation-validated) |
| `report.py` | `reports/research_report.py`, `reports/pdf.py` |

Deployment notes: see [DEPLOY.md](DEPLOY.md).
