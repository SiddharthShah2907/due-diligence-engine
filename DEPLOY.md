# Deployment guide (portfolio / research app)

This is a **research demonstration**, not a production trading or compliance system.

## Local launch

```bash
cd due_diligence_engine
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
# Edit .env:
#   EDGAR_IDENTITY=Your Name you@email.com
#   OPENAI_API_KEY=           # optional
./run_app.sh
```

Or:

```bash
export PYTHONPATH="$(pwd)"
streamlit run src/app.py
```

## Environment variables

| Variable | Required | Purpose |
|----------|----------|---------|
| `EDGAR_IDENTITY` | Strongly recommended | SEC User-Agent (name + email) |
| `OPENAI_API_KEY` | Optional | Qualitative extraction only |

Never commit `.env` or API keys.

## Streamlit Community Cloud (or similar)

1. Push the `due_diligence_engine` folder to a public GitHub repo (without secrets).
2. Create a new app pointing at `src/app.py`.
3. Set secrets in the host UI:
   - `EDGAR_IDENTITY`
   - `OPENAI_API_KEY` (optional)
4. Ensure `requirements.txt` is at the app root the host installs from.
5. Working directory / path: if the repo root is the engine folder, use `src/app.py`.

**Notes for hosts**

- Cold starts will be slow on first SEC fetches.
- Opportunity Scanner should use a **small** universe size (≤15) on free tiers.
- yfinance and EDGAR may rate-limit; the UI must show “unavailable”, not zeros.

## Health checks after deploy

- [ ] Home loads without traceback  
- [ ] Company Research for `AAPL` or `NKE` completes  
- [ ] Missing market data shows a warning, not $0 multiples  
- [ ] No secrets in logs or client HTML  

## What “deployed” does *not* mean

- Not SOC2 / not investment advice  
- Not real-time portfolio monitoring  
- Not guaranteed uptime against SEC or Yahoo endpoints  
