# Medical Deep Research — Automated Biotech Clinical Trial & FDA Catalyst Tracker

An autonomous, sub-\$5/month biotech clinical trial monitoring platform that polls **ClinicalTrials.gov API v2** and **SEC EDGAR 8-K filings**, detects silent Phase 2/3 protocol changes (readout delays, enrollment cuts, halts, endpoint amendments), and generates factual plain-English clinical summaries.

## Architecture ("Compute-Once, Sell-Many" — <\$5/mo Ceiling)
- **Live Public Data (\$0/mo):** Official `ClinicalTrials.gov` API v2 + `data.sec.gov` submissions API.
- **Deterministic Medical Analyzer (\$0/mo):** Runs out of the box with zero API spend.
- **Optional Gemini Refinement (~\$1.50–\$3/mo):** Uses `google-genai` (`gemini-3.5-flash-lite`) via the Interactions API, protected by a **hard SQLite daily (\$0.25) and monthly (\$5.00) circuit breaker**.
- **24/7 Cron Automation (\$0/mo):** Ready-to-run GitHub Actions workflow in `.github/workflows/daily-sync.yml`.
- **Organic Acquisition:** Programmatic SEO pages at `/ticker/<TICKER>` (e.g. `/ticker/MRNA`, `/ticker/VKTX`) + 1-click X/Reddit proof-of-value post generator.
- **Chargeback Protection:** Built-in 1-click self-serve watchlist cancellation (`/api/watchlist/cancel?token=...`) and LemonSqueezy HMAC-verified webhook handler (`/api/webhooks/lemonsqueezy`).

## Quick Start (Local)
```powershell
# 1. Run automated unit tests
python -m unittest discover -s tests -v

# 2. Run a live sync against ClinicalTrials.gov + SEC EDGAR
python pipeline.py

# 3. Launch the local web terminal (http://127.0.0.1:8787)
python server.py
```

## Going Live 24/7 (Optional User Credentials)
Copy `.env.example` to `.env` (or add as GitHub Repository Secrets):
1. `GEMINI_API_KEY` (optional — enables LLM polish strictly capped at \$5/mo)
2. `TELEGRAM_BOT_TOKEN` & `TELEGRAM_ADMIN_CHAT_ID` (free via `@BotFather`)
3. `RESEND_API_KEY` (free 3,000 emails/month)
4. `LEMONSQUEEZY_WEBHOOK_SECRET` (connects \$29/mo Pro checkout to automated watchlist upgrades)

> **Compliance Notice:** Medical Deep Research provides factual public clinical-trial and SEC filing summaries for educational and informational research only. It does not provide personalized investment advice or clinical medical advice.
