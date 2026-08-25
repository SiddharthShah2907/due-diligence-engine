# Due Diligence Engine

**First-pass investment research from SEC filings and market data — with evidence you can audit.**

Python computes financials, scores, screens, and valuations. An optional LLM may extract qualitative language from filings. The model never invents numbers or overrides deterministic results.

---

## Problem

Analysts spend hours on the same first-pass work: pull the 10-K, compute growth and leverage, check cash conversion, scan for concentration language, compare peers, and draft IC notes. Errors in those basics are expensive; fluent summaries without a paper trail are worse.

## What this system does

| Capability | Description |
|------------|-------------|
| **Opportunity Scanner** | Choose a mandate (Growth, Quality, Value, PE, Defensive) → screen a universe → rank fit → open research |
| **Company Research** | Full pack: metrics, trends, changes, peers, valuation, scenarios, red flags with evidence, scorecard, IC memo |
| **Backtest** | Historical t→t+1 association tests (often **underpowered** on liquid large-caps — reported honestly) |

---

## Demo (5 minutes)

1. `./run_app.sh`
2. **Opportunity Scanner** → mandate *Quality* → screen ~12 names → open a top ticker  
3. Or **Company Research** → `NKE` → Analyse  
4. Read Overview → Evidence → IC Memo  

Expected: scores, tables, and clear warnings when market data is rate-limited.

---

## Architecture

```
User
  └─ Streamlit interface (Scanner / Research / Backtest)
        └─ Analysis orchestrator
              ├─ SEC EDGAR (edgartools) + optional yfinance
              ├─ Financial engine (ratios, quality notes)
              ├─ Optional LLM (qualitative extraction only)
              ├─ Red flags · Scorecard · Screening · Scenarios
              └─ Evidence + IC memo + exports
```

---

## Data sources

- **SEC EDGAR / XBRL** via `edgartools` — statements and filing text  
- **yfinance** — market cap / price when available (unofficial; rate limits common)  
- **OpenAI API** (optional) — language extraction only  

---

## Financial methodology (short)

- EBITDA only if D&A is found; EBITDA-based ratios never use EBIT as a substitute  
- FCF = OCF − |Capex| when both exist  
- Total debt = matched ST + LT lines (**not** total liabilities)  
- Missing metrics stay missing and are labeled  

## AI methodology

| Allowed | Not allowed |
|---------|-------------|
| Filing language extraction | Calculating ratios or multiples |
| Memo phrasing around verified numbers | Inventing sources or evidence |
| Diligence questions from flags | Overriding scores or screens |

## Screening

Editable presets. Fit % = share of applied criteria passed. Ranking is deterministic.

## Valuation

EV and multiples from market data + engine fundamentals. Bull/Base/Bear uses explicit growth, margin, and exit multiple assumptions (illustrative, not a full DCF).

## Backtesting

Features at fiscal year **t**; outcomes at **t+1** only.  
**Result on the loaded sample:** several stress hypotheses had insufficient flagged observations — **not** presented as successful predictions. Survivorship bias remains.

---

## Installation

```bash
cd due_diligence_engine
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # set EDGAR_IDENTITY; optional OPENAI_API_KEY
```

## Usage

```bash
python -m pytest tests/ -v
python -m src.analyzer NKE
./run_app.sh
```

See [DEPLOY.md](DEPLOY.md) for Streamlit Cloud-style hosting.

---

## Testing

```bash
python -m pytest tests/ -v
```

Covers financial engine, valuation, scorecard, red flags, peers, screening, backtest panel logic.

---

## Opportunity Scanner universe

The live Opportunity Scanner uses the SEC's current exchange/ticker mapping as a dynamic candidate universe rather than a hard-coded alphabetical list. The app caches the discovery metadata for 24 hours and then performs the expensive SEC/XBRL financial analysis only for the number of companies selected for the run. This avoids pretending that a small hard-coded sample represents the market and avoids fetching thousands of full filings at once.

The SEC notes that its ticker/CIK/exchange association files are periodically updated and are not guaranteed to be complete or perfectly accurate; they are therefore treated as a candidate universe, not a definitive security master. Full-company analysis remains constrained by SEC/API throughput and data availability.

## Limitations

- US SEC focus; XBRL quality varies by issuer  
- Market data often rate-limited  
- Backtest underpowered on healthy mega-caps  
- Scenario valuation is illustrative  
- **Not investment advice; not production risk infrastructure**

---

## License / disclaimer

Portfolio research prototype. Verify every figure against primary SEC filings before any decision.
