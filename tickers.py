"""Curated 91-company public clinical-stage biotech universe verified against live SEC EDGAR CIKs."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any
import requests

from config import BASE_DIR, SETTINGS

UNIVERSE_JSON_PATH = BASE_DIR / "biotech_universe.json"


@dataclass(frozen=True)
class BiotechCompany:
    ticker: str
    company_name: str
    cik: str
    sponsor_query: str
    sponsor_aliases: tuple[str, ...]
    focus_area: str


def _load_universe(path: Path = UNIVERSE_JSON_PATH) -> tuple[BiotechCompany, ...]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return tuple(
        BiotechCompany(
            ticker=item["ticker"],
            company_name=item["company_name"],
            cik=item["cik"],
            sponsor_query=item["sponsor_query"],
            sponsor_aliases=tuple(item["sponsor_aliases"]),
            focus_area=item["focus_area"],
        )
        for item in raw
    )


BIOTECH_UNIVERSE: tuple[BiotechCompany, ...] = _load_universe()
UNIVERSE_BY_TICKER: dict[str, BiotechCompany] = {c.ticker: c for c in BIOTECH_UNIVERSE}


def fetch_sec_ticker_lookup() -> dict[str, dict[str, Any]]:
    """Fetch live SEC EDGAR ticker -> {cik, title} dictionary for verification."""
    url = "https://www.sec.gov/files/company_tickers.json"
    resp = requests.get(
        url,
        headers={"User-Agent": SETTINGS.sec_user_agent, "Accept": "application/json"},
        timeout=SETTINGS.http_timeout_sec,
    )
    resp.raise_for_status()
    raw = resp.json()
    lookup: dict[str, dict[str, Any]] = {}
    for entry in raw.values():
        ticker = str(entry.get("ticker", "")).upper().strip()
        if ticker:
            lookup[ticker] = {
                "cik": f"{int(entry['cik_str']):010d}",
                "title": str(entry.get("title", "")).strip(),
            }
    return lookup


def sponsor_matches_company(lead_sponsor_name: str, company: BiotechCompany) -> bool:
    """Strictly verify lead sponsor matches the public company (prevents investigator-initiated noise)."""
    lowered = (lead_sponsor_name or "").strip().lower()
    if not lowered:
        return False
    for alias in company.sponsor_aliases:
        alias_l = alias.lower()
        if alias_l in lowered or lowered in alias_l:
            return True
    return False
