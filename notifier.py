"""Free-tier alerting & distribution notifier (Telegram Bot API, Resend Email, and delayed X/Reddit snippets)."""

from __future__ import annotations

import logging
from typing import Any
import requests

from config import SETTINGS
from database import Database

log = logging.getLogger("trialdiff.notifier")

DISCLAIMER = "Informational clinical registry summary only — not investment or medical advice."


def format_public_social_post(signal: dict[str, Any]) -> str:
    """Format a factual, 24h-delayed proof-of-value post for X / Reddit organic acquisition."""
    sev_tag = {
        "CRITICAL": "[CRITICAL SIGNAL]",
        "HIGH": "[HIGH SIGNAL]",
        "MEDIUM": "[TRIAL UPDATE]",
        "LOW": "[REGISTRY WATCH]",
    }.get(signal["severity"], "[UPDATE]")

    change_line = ""
    if signal.get("old_value") and signal.get("new_value"):
        change_line = f"\nChange ({signal['field_changed']}): {signal['old_value']} -> {signal['new_value']}"
    elif signal.get("new_value"):
        change_line = f"\nDetail: {signal['field_changed']} = {signal['new_value']}"

    return (
        f"{sev_tag} {signal['clinical_headline']}{change_line}\n"
        f"{signal['clinical_summary']}\n"
        f"Source: https://clinicaltrials.gov/study/{signal['nct_id']}\n"
        f"({DISCLAIMER})"
    )


def send_telegram_message(chat_id: str, text: str) -> bool:
    if not SETTINGS.telegram_bot_token or not chat_id:
        return False
    url = f"https://api.telegram.org/bot{SETTINGS.telegram_bot_token}/sendMessage"
    try:
        resp = requests.post(
            url,
            json={"chat_id": chat_id, "text": text, "disable_web_page_preview": True},
            timeout=10,
        )
        return resp.ok
    except Exception as exc:
        log.warning("Telegram delivery failed: %s", exc)
        return False


def send_resend_email(to_email: str, subject: str, html_body: str) -> bool:
    if not SETTINGS.resend_api_key or not to_email:
        return False
    try:
        resp = requests.post(
            "https://api.resend.com/emails",
            headers={
                "Authorization": f"Bearer {SETTINGS.resend_api_key}",
                "Content-Type": "application/json",
            },
            json={
                "from": SETTINGS.resend_from_email,
                "to": [to_email],
                "subject": subject,
                "html": html_body,
            },
            timeout=10,
        )
        return resp.ok
    except Exception as exc:
        log.warning("Resend email delivery failed: %s", exc)
        return False


def notify_admin_exception(message: str) -> None:
    """Exception-only human ping when a circuit breaker trips or spend cap locks."""
    if SETTINGS.telegram_admin_chat_id:
        send_telegram_message(SETTINGS.telegram_admin_chat_id, f"[Medical Deep Research Alert] {message}")


def fetch_remote_d1_pro_subscribers() -> list[dict[str, Any]]:
    """Pull active Pro subscribers from Cloudflare D1 Edge API when MDR_INTERNAL_API_SECRET is set."""
    if not SETTINGS.d1_internal_secret or not SETTINGS.d1_subscribers_url:
        return []
    try:
        resp = requests.get(
            SETTINGS.d1_subscribers_url,
            headers={"Authorization": f"Bearer {SETTINGS.d1_internal_secret}"},
            timeout=12,
        )
        if not resp.ok:
            log.warning("Remote D1 subscriber fetch returned HTTP %s", resp.status_code)
            return []
        return resp.json().get("subscribers") or []
    except Exception as exc:
        log.warning("Remote D1 subscriber fetch failed: %s", exc)
        return []


def broadcast_public_telegram_alerts(new_signals: list[dict[str, Any]]) -> int:
    """Auto-post top Critical/High catches to a free public Telegram channel for organic growth."""
    if not SETTINGS.telegram_bot_token or not SETTINGS.telegram_public_channel_id:
        return 0
    top = [s for s in new_signals if s.get("severity") in ("CRITICAL", "HIGH")][:3]
    sent = 0
    for sig in top:
        ticker = sig["ticker"]
        text = (
            f"{format_public_social_post(sig)}\n\n"
            f"Full ${ticker} Catalyst Page: https://medical-deep-research.pages.dev/ticker/{ticker}/\n"
            f"Instant Real-Time Pro Watchlist ($29/mo): https://medical-deep-research.pages.dev/"
        )
        if send_telegram_message(SETTINGS.telegram_public_channel_id, text):
            sent += 1
    return sent


def dispatch_watchlist_alerts(db: Database, new_signals: list[dict[str, Any]]) -> int:
    """Deliver real-time alerts to active Pro watchlist subscribers (local SQLite + remote Cloudflare D1)."""
    if not new_signals:
        return 0

    broadcast_public_telegram_alerts(new_signals)

    watchlists = list(db.get_active_watchlists())
    remote_subs = fetch_remote_d1_pro_subscribers()
    seen_emails = {w["email"] for w in watchlists}
    for rs in remote_subs:
        if rs.get("email") not in seen_emails:
            watchlists.append(rs)
    if not watchlists:
        return 0

    sent_count = 0
    for sub in watchlists:
        # Pro subscribers get instant alerts; Free subscribers only get digest summaries
        if sub["plan"] != "pro":
            continue
        watched = set(sub["tickers"])
        matched = [s for s in new_signals if s["ticker"] in watched or "*" in watched]
        if not matched:
            continue

        lines = [format_public_social_post(s) for s in matched[:5]]
        body_text = "\n\n---\n\n".join(lines)

        if sub.get("telegram_chat_id") and send_telegram_message(sub["telegram_chat_id"], body_text):
            sent_count += 1
        elif sub.get("email") and SETTINGS.resend_api_key:
            html_items = "".join(
                f"<p><strong>{s['clinical_headline']}</strong><br>{s['clinical_summary']}<br>"
                f"<a href='https://clinicaltrials.gov/study/{s['nct_id']}'>{s['nct_id']}</a></p>"
                for s in matched[:5]
            )
            html = (
                f"<h3>Medical Deep Research Real-Time Watchlist Alert ({len(matched)} update(s))</h3>"
                f"{html_items}"
                f"<p style='font-size:11px;color:#666'>{DISCLAIMER}</p>"
            )
            if send_resend_email(sub["email"], f"Medical Deep Research Alert: {matched[0]['clinical_headline']}", html):
                sent_count += 1
    return sent_count
