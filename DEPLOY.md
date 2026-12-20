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
   ANTHROPIC_API_KEY = "..."     # optional; also needs ATLAS_PUBLIC_LLM = "1" on a public deployment
   ```
   Use your own name and email in `EDGAR_IDENTITY`: the SEC requires a real contact and may block the
   default.
3. `.streamlit/config.toml` (committed) sets the dark theme, keeps XSRF protection on and limits uploads to
   10 MB. Don't disable CORS or XSRF protection.
4. **Public mode.** A shared deployment serves every visitor from one instance, so ATLAS runs in public
   mode there: each visitor's watchlist lives in their own browser session (with download / upload to keep
   it), and AI synthesis stays off even when an API key is set. Public mode switches on by itself on
   Streamlit Community Cloud; elsewhere set `ATLAS_PUBLIC = "1"` (or `"0"` to force a private,
   file-backed watchlist on a single-user host).
5. **AI synthesis on a public deployment** spends the owner's API credits on every visitor's behalf, so it
   is opt-in: set `ATLAS_PUBLIC_LLM = "1"` as well as the key. Each visitor may then generate
   `ATLAS_LLM_REPORTS_PER_SESSION` AI-assisted diligence reports (default 3; each is up to 12 short
   model calls). Rule-based reports are unlimited. Set a spend limit on the API key as well.
6. The disk cache (`data/cache`) is capped at `ATLAS_CACHE_MAX_MB` (default 2000); beyond it the least
   recently written files are removed (they are refetched from SEC EDGAR when next needed). In private
   mode the watchlist file lives in `data/user`; on hosts with ephemeral disks it resets on restart, so
   point `ATLAS_USER_DIR` at persistent storage if the host provides it.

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
- [ ] Public deployment: the sidebar says "Shared deployment"; a watchlist added in one browser does not
      appear in another; Portfolio → "Save or restore your watchlist" downloads and re-uploads it
