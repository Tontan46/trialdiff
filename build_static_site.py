"""Generate the $0/month GitHub Pages static site + programmatic SEO ticker pages into docs/."""

from __future__ import annotations

import html
import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from config import BASE_DIR, SETTINGS
from database import Database
from notifier import DISCLAIMER, format_public_social_post

DOCS_DIR = BASE_DIR / "docs"
STATIC_SRC = BASE_DIR / "static"
SITE_BASE_URL = os.getenv("TRIALDIFF_SITE_URL", "https://medical-deep-research.pages.dev").rstrip("/")
PRO_CHECKOUT_URL = os.getenv(
    "TRIALDIFF_PRO_CHECKOUT_URL", "https://buy.stripe.com/aFa00i35W69e5lk7H29R600"
).strip()


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _render_static_seo_ticker_page(detail: dict[str, Any]) -> str:
    co = detail["company"]
    ticker = html.escape(co["ticker"])
    name = html.escape(co["company_name"])
    focus = html.escape(co["focus_area"])
    trials = detail["trials"]
    signals = detail["signals"]
    filings = detail["sec_filings"]

    title = f"${ticker} ({name}) Phase 2/3 Clinical Trial Catalysts & Diffs | Medical Deep Research"
    desc = (
        f"Automated daily ClinicalTrials.gov Phase 2/3 catalyst monitor and SEC 8-K tracker for "
        f"{name} (${ticker}). {len(trials)} tracked trials and {len(signals)} recent clinical signals."
    )
    canonical = f"{SITE_BASE_URL}/ticker/{co['ticker']}/"

    ld_json = json.dumps(
        {
            "@context": "https://schema.org",
            "@type": "WebPage",
            "name": title,
            "description": desc,
            "url": canonical,
            "about": {
                "@type": "Corporation",
                "name": co["company_name"],
                "tickerSymbol": co["ticker"],
            },
        }
    )

    signal_cards = []
    for s in signals[:20]:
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
  <link rel="canonical" href="{html.escape(canonical)}">
  <script type="application/ld+json">{ld_json}</script>
  <link rel="stylesheet" href="../../static/styles.css">
</head>
<body>
  <header class="topbar">
    <div class="topbar-inner">
      <a class="brand" href="../../">
        <span class="brand-dot"></span>
        <span>Medical Deep Research</span>
        <span class="badge-beta">SEO CATALYST PAGE</span>
      </a>
      <a class="btn btn-secondary" href="../../">&larr; Back to Live Terminal</a>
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


def build_static_site(db: Database | None = None) -> dict[str, Any]:
    db = db or Database()
    if DOCS_DIR.exists():
        shutil.rmtree(DOCS_DIR)
    (DOCS_DIR / "static").mkdir(parents=True, exist_ok=True)
    (DOCS_DIR / "data" / "ticker").mkdir(parents=True, exist_ok=True)
    (DOCS_DIR / "ticker").mkdir(parents=True, exist_ok=True)

    # 1. Prevent Jekyll from interfering with underscore/json assets
    (DOCS_DIR / ".nojekyll").write_text("", encoding="utf-8")

    # 2. Copy CSS & JS assets
    for asset in ("styles.css", "app.js"):
        shutil.copy2(STATIC_SRC / asset, DOCS_DIR / "static" / asset)

    # 3. Build docs/index.html with static-mode runtime config + relative asset paths
    raw_index = (STATIC_SRC / "index.html").read_text(encoding="utf-8")
    runtime_cfg = json.dumps(
        {
            "staticMode": True,
            "liveApiEnabled": SITE_BASE_URL.endswith(".pages.dev") or os.getenv("MDR_LIVE_API", "1") == "1",
            "siteBaseUrl": SITE_BASE_URL,
            "proCheckoutUrl": PRO_CHECKOUT_URL,
            "freeDelayHours": SETTINGS.free_delay_hours,
            "proPriceUsd": SETTINGS.pro_price_usd,
        }
    )
    static_index = (
        raw_index.replace('href="/static/styles.css"', 'href="./static/styles.css"')
        .replace('href="/"', 'href="./"')
        .replace(
            '<script src="/static/app.js"></script>',
            f"<script>window.TRIALDIFF_CONFIG = {runtime_cfg};</script>\n  <script src=\"./static/app.js\"></script>",
        )
    )
    (DOCS_DIR / "index.html").write_text(static_index, encoding="utf-8")

    # 4. Export static JSON datasets matching /api/* responses
    overview = db.get_overview()
    overview["sync_state"] = {"running": False, "last_result": overview.get("last_sync")}
    overview["built_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    _write_json(DOCS_DIR / "data" / "overview.json", overview)

    companies = db.get_companies_summary()
    _write_json(DOCS_DIR / "data" / "tickers.json", {"companies": companies})

    feed_items = db.get_feed(limit=250)
    for item in feed_items:
        item["social_draft"] = format_public_social_post(item)
    _write_json(DOCS_DIR / "data" / "feed.json", {"items": feed_items})

    # 5. Export per-ticker JSON + server-style programmatic SEO pages
    seo_urls = [f"{SITE_BASE_URL}/"]
    pages_built = 0
    for co in companies:
        tk = co["ticker"]
        detail = db.get_ticker_detail(tk)
        if not detail:
            continue
        _write_json(DOCS_DIR / "data" / "ticker" / f"{tk}.json", detail)
        page_dir = DOCS_DIR / "ticker" / tk
        page_dir.mkdir(parents=True, exist_ok=True)
        (page_dir / "index.html").write_text(_render_static_seo_ticker_page(detail), encoding="utf-8")
        seo_urls.append(f"{SITE_BASE_URL}/ticker/{tk}/")
        pages_built += 1

    # 6. Generate sitemap.xml and robots.txt for Google SEO indexing
    today_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    url_nodes = "\n".join(
        f"  <url><loc>{html.escape(u)}</loc><lastmod>{today_iso}</lastmod><changefreq>daily</changefreq></url>"
        for u in seo_urls
    )
    sitemap = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{url_nodes}\n"
        "</urlset>\n"
    )
    (DOCS_DIR / "sitemap.xml").write_text(sitemap, encoding="utf-8")
    (DOCS_DIR / "robots.txt").write_text(
        f"User-agent: *\nAllow: /\nSitemap: {SITE_BASE_URL}/sitemap.xml\n", encoding="utf-8"
    )

    return {
        "docs_dir": str(DOCS_DIR),
        "seo_pages_built": pages_built,
        "signals_exported": len(feed_items),
        "sitemap_urls": len(seo_urls),
    }


if __name__ == "__main__":
    summary = build_static_site()
    print(json.dumps(summary, indent=2))
