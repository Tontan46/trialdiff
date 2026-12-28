"""TrialDiff Web Server: Institutional Dashboard, Programmatic SEO Ticker Pages, and Safe REST API."""

from __future__ import annotations

import hashlib
import hmac
import html
import json
import logging
import mimetypes
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from config import BASE_DIR, SETTINGS
from database import Database
from notifier import DISCLAIMER, format_public_social_post
from pipeline import run_sync

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
log = logging.getLogger("trialdiff.server")

STATIC_DIR = BASE_DIR / "static"
DB = Database()

# Lightweight in-memory guardrails against abuse / runaway button clicks
_SYNC_LOCK = threading.Lock()
_SYNC_STATE: dict[str, Any] = {"running": False, "last_result": None, "last_started": 0.0}
_RATE_LIMITS: dict[str, list[float]] = {}


def _check_rate_limit(client_ip: str, bucket: str, max_hits: int, window_sec: int) -> bool:
    key = f"{client_ip}:{bucket}"
    now = time.time()
    hits = [t for t in _RATE_LIMITS.get(key, []) if now - t < window_sec]
    if len(hits) >= max_hits:
        _RATE_LIMITS[key] = hits
        return False
    hits.append(now)
    _RATE_LIMITS[key] = hits
    return True


def render_seo_ticker_page(detail: dict[str, Any]) -> str:
    """Server-side rendered SEO landing page for each biotech ticker (/ticker/MRNA, etc.)."""
    co = detail["company"]
    ticker = html.escape(co["ticker"])
    name = html.escape(co["company_name"])
    focus = html.escape(co["focus_area"])
    trials = detail["trials"]
    signals = detail["signals"]
    filings = detail["sec_filings"]

    title = f"${ticker} ({name}) Phase 2/3 Clinical Trial Catalysts & Diffs | Medical Deep Research"
    desc = (
        f"Track live ClinicalTrials.gov Phase 2 and Phase 3 trial updates, primary completion date shifts, "
        f"and SEC 8-K filings for {name} (${ticker}). {len(trials)} trials and {len(signals)} recent signals."
    )

    ld_json = json.dumps(
        {
            "@context": "https://schema.org",
            "@type": "WebPage",
            "name": title,
            "description": desc,
            "about": {"@type": "Corporation", "name": co["company_name"], "tickerSymbol": co["ticker"]},
        }
    )

    signal_cards = []
    for s in signals[:15]:
        sev = html.escape(s["severity"])
        head = html.escape(s["clinical_headline"])
        body = html.escape(s["clinical_summary"])
        nct = html.escape(s["nct_id"])
        rdate = html.escape(s.get("registry_date") or s.get("detected_at", "")[:10])
        signal_cards.append(
            f"""
            <article class="signal-card sev-{sev.lower()}">
              <div class="card-meta">
                <span class="pill pill-{sev.lower()}">{sev}</span>
                <span class="mono">{nct}</span>
                <span class="muted">Registry: {rdate}</span>
              </div>
              <h3>{head}</h3>
              <p>{body}</p>
              <a class="ext-link" href="https://clinicaltrials.gov/study/{nct}" target="_blank" rel="noopener">
                Verify on ClinicalTrials.gov &rarr;
              </a>
            </article>
            """
        )

    trial_rows = []
    for t in trials:
        nct = html.escape(t["nct_id"])
        btitle = html.escape(t["brief_title"][:115])
        phase = html.escape(t["phase"])
        st = html.escape(t["overall_status"])
        pcd = html.escape(t.get("primary_completion_date") or "TBD")
        enr = html.escape(str(t.get("enrollment_count") or "—"))
        upd = html.escape(t.get("last_update_post_date") or "—")
        trial_rows.append(
            f"""
            <tr>
              <td class="mono"><a href="https://clinicaltrials.gov/study/{nct}" target="_blank" rel="noopener">{nct}</a></td>
              <td>{btitle}</td>
              <td><span class="pill pill-neutral">{phase}</span></td>
              <td class="mono">{st}</td>
              <td class="mono">{enr}</td>
              <td class="mono">{pcd}</td>
              <td class="mono">{upd}</td>
            </tr>
            """
        )

    sec_items = []
    for f in filings:
        form = html.escape(f["form_type"])
        fdate = html.escape(f["filing_date"])
        fdesc = html.escape(f["description"])
        furl = html.escape(f["sec_url"])
        sec_items.append(
            f"<li><span class='pill pill-neutral'>{form}</span> <span class='mono'>{fdate}</span> "
            f"<a href='{furl}' target='_blank' rel='noopener'>{fdesc} &rarr;</a></li>"
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html.escape(title)}</title>
  <meta name="description" content="{html.escape(desc)}">
  <script type="application/ld+json">{ld_json}</script>
  <link rel="stylesheet" href="/static/styles.css">
</head>
<body>
  <header class="topbar">
    <div class="topbar-inner">
      <a class="brand" href="/">
        <span class="brand-dot"></span>
        <span>Medical Deep Research</span>
        <span class="badge-beta">SEO CATALYST PAGE</span>
      </a>
      <a class="btn btn-secondary" href="/">&larr; Back to Live Terminal</a>
    </div>
  </header>

  <main class="container seo-page">
    <section class="seo-hero">
      <div class="seo-hero-top">
        <div>
          <span class="ticker-tag-lg">${ticker}</span>
          <h1>{name}</h1>
          <p class="muted">{focus} &middot; SEC CIK <span class="mono">{html.escape(co['cik'])}</span></p>
        </div>
        <div class="seo-kpis">
          <div class="mini-kpi"><span>Tracked Phase 2/3</span><strong>{len(trials)}</strong></div>
          <div class="mini-kpi"><span>Detected Signals</span><strong>{len(signals)}</strong></div>
          <div class="mini-kpi"><span>Recent SEC Filings</span><strong>{len(filings)}</strong></div>
        </div>
      </div>
    </section>

    <section class="panel">
      <h2>Recent Clinical Registry Signals &amp; Diffs</h2>
      <div class="signal-list">
        {''.join(signal_cards) if signal_cards else '<p class="muted">No recent signals indexed yet for this ticker.</p>'}
      </div>
    </section>

    <section class="panel">
      <h2>Tracked Phase 2 &amp; Phase 3 Trials (ClinicalTrials.gov API v2)</h2>
      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>NCT ID</th><th>Study Title</th><th>Phase</th><th>Status</th><th>N</th><th>Primary Completion</th><th>Last Updated</th>
            </tr>
          </thead>
          <tbody>
            {''.join(trial_rows) if trial_rows else '<tr><td colspan="7" class="muted">No Phase 2/3 studies matched.</td></tr>'}
          </tbody>
        </table>
      </div>
    </section>

    <section class="panel">
      <h2>Official SEC EDGAR Filings</h2>
      <ul class="sec-list">
        {''.join(sec_items) if sec_items else '<li class="muted">No recent SEC filings cached.</li>'}
      </ul>
    </section>

    <footer class="disclaimer-bar">{html.escape(DISCLAIMER)}</footer>
  </main>
</body>
</html>
"""


class TrialDiffHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        log.info("%s - %s", self.address_string(), format % args)

    def _send_json(self, payload: Any, status: int = 200) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _send_html(self, body: str, status: int = 200) -> None:
        raw = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _read_json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0 or length > 1_000_000:
            return {}
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        if path == "/" or path == "/index.html":
            index_file = STATIC_DIR / "index.html"
            if not index_file.exists():
                self._send_html("<h1>Static assets missing</h1>", 500)
                return
            self._send_html(index_file.read_text(encoding="utf-8"))
            return

        if path.startswith("/static/"):
            rel = path.removeprefix("/static/")
            candidate = (STATIC_DIR / rel).resolve()
            if not str(candidate).startswith(str(STATIC_DIR.resolve())) or not candidate.is_file():
                self._send_json({"error": "Not found"}, 404)
                return
            ctype, _ = mimetypes.guess_type(str(candidate))
            raw = candidate.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", f"{ctype or 'application/octet-stream'}; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return

        if path.startswith("/ticker/"):
            ticker = path.removeprefix("/ticker/").strip("/").upper()
            detail = DB.get_ticker_detail(ticker)
            if not detail:
                self._send_html(f"<h1>Ticker {html.escape(ticker)} not found</h1>", 404)
                return
            self._send_html(render_seo_ticker_page(detail))
            return

        if path == "/api/overview":
            data = DB.get_overview()
            data["sync_state"] = {
                "running": _SYNC_STATE["running"],
                "last_result": _SYNC_STATE["last_result"],
            }
            self._send_json(data)
            return

        if path == "/api/feed":
            ticker = (qs.get("ticker", [""])[0] or "").strip() or None
            phase = (qs.get("phase", [""])[0] or "").strip() or None
            severity = (qs.get("severity", [""])[0] or "").strip() or None
            direction = (qs.get("direction", [""])[0] or "").strip() or None
            tier = (qs.get("tier", ["pro"])[0] or "pro").lower()
            items = DB.get_feed(
                ticker=ticker, phase=phase, severity=severity, direction=direction, limit=100
            )
            if tier == "free":
                # Free visitors get 24h-delayed alerts; newest Critical/High signals are teased for Pro upgrade
                for idx, item in enumerate(items):
                    if idx < 3 and item["severity"] in ("CRITICAL", "HIGH"):
                        item["pro_locked"] = True
                        item["clinical_summary"] = (
                            f"Real-time clinical breakdown locked for {SETTINGS.free_delay_hours}h on the Free tier. "
                            f"Pro subscribers (${SETTINGS.pro_price_usd}/mo) receive instant Telegram/email alerts "
                            "the minute ClinicalTrials.gov publishes changes."
                        )
                    else:
                        item["pro_locked"] = False
            else:
                for item in items:
                    item["pro_locked"] = False
            self._send_json({"items": items, "tier": tier})
            return

        if path == "/api/tickers":
            self._send_json({"companies": DB.get_companies_summary()})
            return

        if path.startswith("/api/ticker/"):
            ticker = path.removeprefix("/api/ticker/").strip("/").upper()
            detail = DB.get_ticker_detail(ticker)
            if not detail:
                self._send_json({"error": f"Ticker {ticker} not tracked"}, 404)
                return
            self._send_json(detail)
            return

        if path.startswith("/api/social-draft/"):
            try:
                diff_id = int(path.removeprefix("/api/social-draft/").strip("/"))
            except ValueError:
                self._send_json({"error": "Invalid signal id"}, 400)
                return
            items = [i for i in DB.get_feed(limit=200) if i["id"] == diff_id]
            if not items:
                self._send_json({"error": "Signal not found"}, 404)
                return
            self._send_json({"draft": format_public_social_post(items[0])})
            return

        if path == "/api/watchlist/cancel":
            token = (qs.get("token", [""])[0] or "").strip()
            ok = bool(token) and DB.cancel_watchlist(token)
            msg = (
                "Your Medical Deep Research watchlist subscription has been cancelled immediately (zero hassle, no charges)."
                if ok
                else "Cancellation token was invalid or already cancelled."
            )
            self._send_html(
                f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Medical Deep Research Cancellation</title>
                <link rel="stylesheet" href="/static/styles.css"></head>
                <body><main class="container" style="padding:64px 20px;max-width:560px">
                <div class="panel"><h2>1-Click Self-Serve Cancellation</h2><p>{html.escape(msg)}</p>
                <p><a class="btn btn-primary" href="/">Return to Medical Deep Research</a></p></div></main></body></html>"""
            )
            return

        self._send_json({"error": "Endpoint not found"}, 404)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        client_ip = self.client_address[0]

        if path == "/api/sync":
            if not _check_rate_limit(client_ip, "sync", max_hits=3, window_sec=120):
                self._send_json({"error": "Sync rate limit active. Try again in 2 minutes."}, 429)
                return
            if _SYNC_STATE["running"]:
                self._send_json({"status": "already_running", "running": True}, 202)
                return

            def _worker() -> None:
                with _SYNC_LOCK:
                    _SYNC_STATE["running"] = True
                    _SYNC_STATE["last_started"] = time.time()
                    try:
                        _SYNC_STATE["last_result"] = run_sync(db=DB)
                    except Exception as exc:
                        log.exception("Background sync failed")
                        _SYNC_STATE["last_result"] = {"status": "ERROR", "error": str(exc)}
                    finally:
                        _SYNC_STATE["running"] = False

            threading.Thread(target=_worker, daemon=True).start()
            self._send_json({"status": "started", "running": True}, 202)
            return

        if path == "/api/watchlist":
            if not _check_rate_limit(client_ip, "watchlist", max_hits=15, window_sec=300):
                self._send_json({"error": "Too many watchlist updates. Please wait."}, 429)
                return
            try:
                body = self._read_json_body()
            except json.JSONDecodeError:
                self._send_json({"error": "Invalid JSON body"}, 400)
                return
            email = str(body.get("email") or "").strip()
            if "@" not in email or "." not in email:
                self._send_json({"error": "Please enter a valid email address."}, 400)
                return
            tickers = body.get("tickers") or []
            if not isinstance(tickers, list) or not tickers:
                self._send_json({"error": "Select at least one ticker to watch."}, 400)
                return
            plan = "pro" if str(body.get("plan", "free")).lower() == "pro" else "free"
            tg = str(body.get("telegram_chat_id") or "").strip() or None
            sub = DB.upsert_watchlist(email=email, tickers=tickers, telegram_chat_id=tg, plan=plan)
            sub["cancel_url"] = f"/api/watchlist/cancel?token={sub['cancel_token']}"
            self._send_json(sub, HTTPStatus.CREATED)
            return

        if path == "/api/webhooks/lemonsqueezy":
            length = int(self.headers.get("Content-Length", "0") or "0")
            raw = self.rfile.read(length) if 0 < length <= 1_000_000 else b""
            if SETTINGS.webhook_secret:
                sig = self.headers.get("X-Signature", "")
                expected = hmac.new(
                    SETTINGS.webhook_secret.encode("utf-8"), raw, hashlib.sha256
                ).hexdigest()
                if not hmac.compare_digest(sig, expected):
                    self._send_json({"error": "Invalid webhook signature"}, 401)
                    return
            payload = json.loads(raw.decode("utf-8") or "{}")
            event_name = (payload.get("meta") or {}).get("event_name", "")
            attrs = (payload.get("data") or {}).get("attributes") or {}
            email = str(attrs.get("user_email") or "").strip()
            if email and event_name in ("subscription_created", "subscription_resumed", "order_created"):
                DB.upsert_watchlist(email=email, tickers=["*"], plan="pro")
            elif email and event_name in ("subscription_cancelled", "subscription_expired"):
                DB.upsert_watchlist(email=email, tickers=["*"], plan="free")
            self._send_json({"received": True, "event": event_name})
            return

        self._send_json({"error": "Endpoint not found"}, 404)


def run_server(host: str = SETTINGS.host, port: int = SETTINGS.port) -> None:
    httpd = ThreadingHTTPServer((host, port), TrialDiffHandler)
    log.info("TrialDiff running at http://%s:%d", host, port)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        log.info("Shutting down TrialDiff server.")
    finally:
        httpd.server_close()


if __name__ == "__main__":
    run_server()
