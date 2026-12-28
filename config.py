"""Configuration and strict budget/circuit-breaker guardrails for TrialDiff."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "trialdiff.db"


def _load_dotenv(env_path: Path) -> None:
    """Minimal, dependency-free .env loader."""
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


_load_dotenv(BASE_DIR / ".env")


@dataclass(frozen=True)
class Settings:
    # Hard financial guardrails (strictly below the user's $10/month ceiling)
    max_monthly_usd: float = float(os.getenv("TRIALDIFF_MAX_MONTHLY_USD", "5.00"))
    max_daily_usd: float = float(os.getenv("TRIALDIFF_MAX_DAILY_USD", "0.25"))
    max_retries: int = int(os.getenv("TRIALDIFF_MAX_RETRIES", "2"))
    error_rate_kill_switch: float = float(os.getenv("TRIALDIFF_ERROR_KILL_SWITCH", "0.35"))

    # Gemini API (optional — pipeline runs at $0.00 deterministic mode without a key)
    gemini_api_key: str = os.getenv("GEMINI_API_KEY", "").strip()
    gemini_model: str = os.getenv("TRIALDIFF_GEMINI_MODEL", "gemini-3.5-flash-lite")
    # Conservative token pricing estimate (USD per 1M tokens) for budget enforcement
    est_input_usd_per_1m: float = 0.15
    est_output_usd_per_1m: float = 0.60

    # Public API politeness & timeouts
    ct_user_agent: str = os.getenv("TRIALDIFF_CT_UA", "TrialDiff/1.0 (biotech-catalyst-research)")
    sec_user_agent: str = os.getenv(
        "TRIALDIFF_SEC_UA", "TrialDiffResearch/1.0 (admin@trialdiff.local)"
    )
    http_timeout_sec: int = int(os.getenv("TRIALDIFF_HTTP_TIMEOUT", "20"))
    max_studies_per_company: int = int(os.getenv("TRIALDIFF_STUDIES_PER_CO", "8"))

    # Business / SaaS settings
    free_delay_hours: int = int(os.getenv("TRIALDIFF_FREE_DELAY_HOURS", "24"))
    pro_price_usd: int = int(os.getenv("TRIALDIFF_PRO_PRICE_USD", "29"))

    # Optional outbound alert channels (100% free tier)
    telegram_bot_token: str = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    telegram_admin_chat_id: str = os.getenv("TELEGRAM_ADMIN_CHAT_ID", "").strip()
    telegram_public_channel_id: str = os.getenv("TELEGRAM_PUBLIC_CHANNEL_ID", "").strip()
    resend_api_key: str = os.getenv("RESEND_API_KEY", "").strip()
    resend_from_email: str = os.getenv("RESEND_FROM_EMAIL", "alerts@medicaldeepresearch.local").strip()

    # Optional Cloudflare D1 subscriber bridge for automated Pro alerts from GitHub Actions
    d1_subscribers_url: str = os.getenv(
        "MDR_D1_SUBSCRIBERS_URL", "https://medical-deep-research.pages.dev/api/internal/subscribers"
    ).strip()
    d1_internal_secret: str = os.getenv("MDR_INTERNAL_API_SECRET", "").strip()

    # Optional LemonSqueezy / Stripe webhook secret
    webhook_secret: str = os.getenv("LEMONSQUEEZY_WEBHOOK_SECRET", "").strip()

    # Web server
    host: str = os.getenv("TRIALDIFF_HOST", "127.0.0.1")
    port: int = int(os.getenv("TRIALDIFF_PORT", "8787"))


SETTINGS = Settings()
