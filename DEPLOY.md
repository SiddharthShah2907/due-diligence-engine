# Deploying ATLAS

ATLAS is a research tool, not a production trading or compliance system.

## Local

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # set EDGAR_IDENTITY; API keys optional
./run_app.sh
```

`run_app.sh` runs `streamlit run atlas/ui/app.py`; the app reads `.env` from the repository root itself (environment variables take precedence). The entry point puts the repository
root on `sys.path` itself, so `streamlit run atlas/ui/app.py` also works from the repository root without
setting `PYTHONPATH`.

## Streamlit Community Cloud (or similar hosts)

1. Main file path: `atlas/ui/app.py`. Requirements: `requirements.txt` at the repository root.
2. Add secrets in the host's secrets UI as **top-level keys** (Streamlit Cloud exposes them as environment
   variables):
   ```toml
   EDGAR_IDENTITY = "Your Name you@example.com"
   ANTHROPIC_API_KEY = "..."     # optional
   ```
3. `.streamlit/config.toml` (committed) sets the dark theme, keeps XSRF protection on and limits uploads to
   10 MB. Don't disable CORS or XSRF protection.
4. The disk cache (`data/cache`) and watchlist (`data/user`) live on the instance's filesystem. On hosts
   with ephemeral disks the watchlist resets on restart. Point `ATLAS_USER_DIR` at persistent storage if
   the host provides it.

## Operational notes

* **SEC fair access**: requests are capped at 8/s (`ATLAS_SEC_MAX_RPS`) and must carry a real contact in
  `EDGAR_IDENTITY`. First loads of a company take a few seconds; later loads come from the cache.
* **Yahoo Finance** is unofficial and often rate-limits cloud IPs. If it fails, ATLAS shows market data as
  unavailable and offers manual price entry. Set `ATLAS_MARKET_DATA=0` to skip it entirely.
* **Outbound hosts needed**: `www.sec.gov`, `data.sec.gov`; optionally `query1.finance.yahoo.com`,
  `query2.finance.yahoo.com`, `fc.yahoo.com`, `api.anthropic.com` / `api.openai.com`.

## Post-deploy checks

- [ ] Overview loads; **Load demonstration company (NKE)** completes
- [ ] Financial Analysis shows statements with hover citations
- [ ] Without market data, multiples show "—" (never $0) and a manual price unlocks them
- [ ] Research Reports → PDF downloads
- [ ] No API keys appear in logs or page source
