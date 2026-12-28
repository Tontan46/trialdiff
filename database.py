"""SQLite persistence layer, snapshot storage, diff records, watchlists, and API spend guardrails."""

from __future__ import annotations

import json
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from config import DATA_DIR, DB_PATH, SETTINGS
from tickers import BIOTECH_UNIVERSE


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def today_key() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def month_key() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


class Database:
    def __init__(self, db_path: Path = DB_PATH) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS companies (
                    ticker TEXT PRIMARY KEY,
                    company_name TEXT NOT NULL,
                    cik TEXT NOT NULL,
                    sponsor_query TEXT NOT NULL,
                    sponsor_aliases_json TEXT NOT NULL,
                    focus_area TEXT NOT NULL,
                    last_synced_at TEXT
                );

                CREATE TABLE IF NOT EXISTS trials (
                    nct_id TEXT PRIMARY KEY,
                    ticker TEXT NOT NULL,
                    lead_sponsor TEXT NOT NULL,
                    brief_title TEXT NOT NULL,
                    phase TEXT NOT NULL,
                    overall_status TEXT NOT NULL,
                    enrollment_count INTEGER,
                    enrollment_type TEXT,
                    primary_completion_date TEXT,
                    primary_completion_type TEXT,
                    completion_date TEXT,
                    last_update_post_date TEXT,
                    conditions_json TEXT NOT NULL,
                    interventions_json TEXT NOT NULL,
                    primary_outcomes_json TEXT NOT NULL,
                    why_stopped TEXT,
                    snapshot_hash TEXT NOT NULL,
                    first_seen_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (ticker) REFERENCES companies(ticker)
                );

                CREATE INDEX IF NOT EXISTS idx_trials_ticker ON trials(ticker);
                CREATE INDEX IF NOT EXISTS idx_trials_last_update ON trials(last_update_post_date DESC);

                CREATE TABLE IF NOT EXISTS trial_diffs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    nct_id TEXT NOT NULL,
                    ticker TEXT NOT NULL,
                    detected_at TEXT NOT NULL,
                    event_source TEXT NOT NULL, -- 'SNAPSHOT_DIFF' | 'LIVE_REGISTRY_UPDATE'
                    diff_type TEXT NOT NULL,
                    severity TEXT NOT NULL,     -- 'CRITICAL' | 'HIGH' | 'MEDIUM' | 'LOW'
                    field_changed TEXT NOT NULL,
                    old_value TEXT,
                    new_value TEXT,
                    clinical_headline TEXT NOT NULL,
                    clinical_summary TEXT NOT NULL,
                    catalyst_direction TEXT NOT NULL, -- 'BEARISH_RISK' | 'BULLISH_SIGNAL' | 'NEUTRAL_WATCH'
                    summary_source TEXT NOT NULL,     -- 'deterministic' | 'gemini'
                    registry_date TEXT,
                    notified INTEGER NOT NULL DEFAULT 0,
                    dedupe_key TEXT UNIQUE NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_diffs_detected ON trial_diffs(detected_at DESC);
                CREATE INDEX IF NOT EXISTS idx_diffs_ticker ON trial_diffs(ticker);
                CREATE INDEX IF NOT EXISTS idx_diffs_severity ON trial_diffs(severity);

                CREATE TABLE IF NOT EXISTS sec_filings (
                    accession_number TEXT PRIMARY KEY,
                    ticker TEXT NOT NULL,
                    form_type TEXT NOT NULL,
                    filing_date TEXT NOT NULL,
                    description TEXT NOT NULL,
                    sec_url TEXT NOT NULL,
                    detected_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_sec_ticker_date ON sec_filings(ticker, filing_date DESC);

                CREATE TABLE IF NOT EXISTS watchlists (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    email TEXT NOT NULL,
                    telegram_chat_id TEXT,
                    tickers_json TEXT NOT NULL,
                    plan TEXT NOT NULL DEFAULT 'free', -- 'free' | 'pro'
                    cancel_token TEXT UNIQUE NOT NULL,
                    active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS api_spend_ledger (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    month_key TEXT NOT NULL,
                    day_key TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    model TEXT NOT NULL,
                    input_tokens INTEGER NOT NULL DEFAULT 0,
                    output_tokens INTEGER NOT NULL DEFAULT 0,
                    estimated_usd REAL NOT NULL DEFAULT 0.0,
                    nct_id TEXT
                );

                CREATE INDEX IF NOT EXISTS idx_spend_month ON api_spend_ledger(month_key);
                CREATE INDEX IF NOT EXISTS idx_spend_day ON api_spend_ledger(day_key);

                CREATE TABLE IF NOT EXISTS sync_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    started_at TEXT NOT NULL,
                    finished_at TEXT,
                    status TEXT NOT NULL, -- 'RUNNING' | 'SUCCESS' | 'CIRCUIT_OPEN' | 'ERROR'
                    companies_checked INTEGER NOT NULL DEFAULT 0,
                    trials_fetched INTEGER NOT NULL DEFAULT 0,
                    diffs_detected INTEGER NOT NULL DEFAULT 0,
                    sec_filings_fetched INTEGER NOT NULL DEFAULT 0,
                    llm_calls INTEGER NOT NULL DEFAULT 0,
                    estimated_usd REAL NOT NULL DEFAULT 0.0,
                    error_message TEXT
                );
                """
            )
            self._seed_companies(conn)

    def _seed_companies(self, conn: sqlite3.Connection) -> None:
        for company in BIOTECH_UNIVERSE:
            conn.execute(
                """
                INSERT INTO companies (
                    ticker, company_name, cik, sponsor_query, sponsor_aliases_json, focus_area
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(ticker) DO UPDATE SET
                    company_name = excluded.company_name,
                    cik = excluded.cik,
                    sponsor_query = excluded.sponsor_query,
                    sponsor_aliases_json = excluded.sponsor_aliases_json,
                    focus_area = excluded.focus_area
                """,
                (
                    company.ticker,
                    company.company_name,
                    company.cik,
                    company.sponsor_query,
                    json.dumps(list(company.sponsor_aliases)),
                    company.focus_area,
                ),
            )

    # ---------- Budget Guardrail Methods ----------

    def get_spend_summary(self) -> dict[str, Any]:
        with self.connect() as conn:
            day_row = conn.execute(
                "SELECT COALESCE(SUM(estimated_usd), 0.0) AS usd, COUNT(*) AS calls "
                "FROM api_spend_ledger WHERE day_key = ?",
                (today_key(),),
            ).fetchone()
            month_row = conn.execute(
                "SELECT COALESCE(SUM(estimated_usd), 0.0) AS usd, COUNT(*) AS calls "
                "FROM api_spend_ledger WHERE month_key = ?",
                (month_key(),),
            ).fetchone()
        daily_usd = round(float(day_row["usd"]), 6)
        monthly_usd = round(float(month_row["usd"]), 6)
        budget_locked = (
            daily_usd >= SETTINGS.max_daily_usd or monthly_usd >= SETTINGS.max_monthly_usd
        )
        return {
            "daily_usd": daily_usd,
            "daily_cap_usd": SETTINGS.max_daily_usd,
            "daily_calls": int(day_row["calls"]),
            "monthly_usd": monthly_usd,
            "monthly_cap_usd": SETTINGS.max_monthly_usd,
            "monthly_calls": int(month_row["calls"]),
            "monthly_pct_used": round(
                min(100.0, (monthly_usd / max(SETTINGS.max_monthly_usd, 0.01)) * 100.0), 2
            ),
            "budget_locked": budget_locked,
            "gemini_configured": bool(SETTINGS.gemini_api_key),
            "gemini_model": SETTINGS.gemini_model,
        }

    def can_spend_llm(self, estimated_call_usd: float = 0.001) -> bool:
        summary = self.get_spend_summary()
        if summary["daily_usd"] + estimated_call_usd > SETTINGS.max_daily_usd:
            return False
        if summary["monthly_usd"] + estimated_call_usd > SETTINGS.max_monthly_usd:
            return False
        return True

    def record_llm_spend(
        self,
        provider: str,
        model: str,
        input_tokens: int,
        output_tokens: int,
        estimated_usd: float,
        nct_id: str | None = None,
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO api_spend_ledger (
                    timestamp, month_key, day_key, provider, model,
                    input_tokens, output_tokens, estimated_usd, nct_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    utc_now_iso(),
                    month_key(),
                    today_key(),
                    provider,
                    model,
                    input_tokens,
                    output_tokens,
                    estimated_usd,
                    nct_id,
                ),
            )

    # ---------- Trial & Diff Methods ----------

    def get_trial(self, nct_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM trials WHERE nct_id = ?", (nct_id,)).fetchone()
        return dict(row) if row else None

    def upsert_trial(self, trial: dict[str, Any]) -> None:
        now = utc_now_iso()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO trials (
                    nct_id, ticker, lead_sponsor, brief_title, phase, overall_status,
                    enrollment_count, enrollment_type, primary_completion_date,
                    primary_completion_type, completion_date, last_update_post_date,
                    conditions_json, interventions_json, primary_outcomes_json,
                    why_stopped, snapshot_hash, first_seen_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(nct_id) DO UPDATE SET
                    ticker = excluded.ticker,
                    lead_sponsor = excluded.lead_sponsor,
                    brief_title = excluded.brief_title,
                    phase = excluded.phase,
                    overall_status = excluded.overall_status,
                    enrollment_count = excluded.enrollment_count,
                    enrollment_type = excluded.enrollment_type,
                    primary_completion_date = excluded.primary_completion_date,
                    primary_completion_type = excluded.primary_completion_type,
                    completion_date = excluded.completion_date,
                    last_update_post_date = excluded.last_update_post_date,
                    conditions_json = excluded.conditions_json,
                    interventions_json = excluded.interventions_json,
                    primary_outcomes_json = excluded.primary_outcomes_json,
                    why_stopped = excluded.why_stopped,
                    snapshot_hash = excluded.snapshot_hash,
                    updated_at = excluded.updated_at
                """,
                (
                    trial["nct_id"],
                    trial["ticker"],
                    trial["lead_sponsor"],
                    trial["brief_title"],
                    trial["phase"],
                    trial["overall_status"],
                    trial["enrollment_count"],
                    trial["enrollment_type"],
                    trial["primary_completion_date"],
                    trial["primary_completion_type"],
                    trial["completion_date"],
                    trial["last_update_post_date"],
                    json.dumps(trial["conditions"]),
                    json.dumps(trial["interventions"]),
                    json.dumps(trial["primary_outcomes"]),
                    trial["why_stopped"],
                    trial["snapshot_hash"],
                    now,
                    now,
                ),
            )

    def insert_diff(self, diff: dict[str, Any]) -> bool:
        """Insert a diff record if its dedupe_key has not been seen yet. Returns True if inserted."""
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO trial_diffs (
                    nct_id, ticker, detected_at, event_source, diff_type, severity,
                    field_changed, old_value, new_value, clinical_headline,
                    clinical_summary, catalyst_direction, summary_source,
                    registry_date, notified, dedupe_key
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                """,
                (
                    diff["nct_id"],
                    diff["ticker"],
                    diff.get("detected_at", utc_now_iso()),
                    diff["event_source"],
                    diff["diff_type"],
                    diff["severity"],
                    diff["field_changed"],
                    diff.get("old_value"),
                    diff.get("new_value"),
                    diff["clinical_headline"],
                    diff["clinical_summary"],
                    diff["catalyst_direction"],
                    diff["summary_source"],
                    diff.get("registry_date"),
                    diff["dedupe_key"],
                ),
            )
            return cur.rowcount > 0

    def upsert_sec_filing(self, filing: dict[str, Any]) -> bool:
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO sec_filings (
                    accession_number, ticker, form_type, filing_date,
                    description, sec_url, detected_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    filing["accession_number"],
                    filing["ticker"],
                    filing["form_type"],
                    filing["filing_date"],
                    filing["description"],
                    filing["sec_url"],
                    utc_now_iso(),
                ),
            )
            return cur.rowcount > 0

    def touch_company_synced(self, ticker: str, cik: str | None = None) -> None:
        with self.connect() as conn:
            if cik:
                conn.execute(
                    "UPDATE companies SET last_synced_at = ?, cik = ? WHERE ticker = ?",
                    (utc_now_iso(), cik, ticker),
                )
            else:
                conn.execute(
                    "UPDATE companies SET last_synced_at = ? WHERE ticker = ?",
                    (utc_now_iso(), ticker),
                )

    def start_sync_run(self) -> int:
        with self.connect() as conn:
            cur = conn.execute(
                "INSERT INTO sync_runs (started_at, status) VALUES (?, 'RUNNING')",
                (utc_now_iso(),),
            )
            return int(cur.lastrowid)

    def finish_sync_run(
        self,
        run_id: int,
        status: str,
        companies_checked: int,
        trials_fetched: int,
        diffs_detected: int,
        sec_filings_fetched: int,
        llm_calls: int,
        estimated_usd: float,
        error_message: str | None = None,
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE sync_runs SET
                    finished_at = ?,
                    status = ?,
                    companies_checked = ?,
                    trials_fetched = ?,
                    diffs_detected = ?,
                    sec_filings_fetched = ?,
                    llm_calls = ?,
                    estimated_usd = ?,
                    error_message = ?
                WHERE id = ?
                """,
                (
                    utc_now_iso(),
                    status,
                    companies_checked,
                    trials_fetched,
                    diffs_detected,
                    sec_filings_fetched,
                    llm_calls,
                    estimated_usd,
                    error_message,
                    run_id,
                ),
            )

    # ---------- Watchlist & Self-Serve Cancel Methods ----------

    def upsert_watchlist(
        self,
        email: str,
        tickers: list[str],
        telegram_chat_id: str | None = None,
        plan: str = "free",
    ) -> dict[str, Any]:
        now = utc_now_iso()
        clean_email = email.strip().lower()
        clean_tickers = sorted({t.strip().upper() for t in tickers if t.strip()})
        with self.connect() as conn:
            existing = conn.execute(
                "SELECT id, cancel_token FROM watchlists WHERE email = ?", (clean_email,)
            ).fetchone()
            if existing:
                conn.execute(
                    """
                    UPDATE watchlists SET
                        tickers_json = ?,
                        telegram_chat_id = COALESCE(?, telegram_chat_id),
                        plan = ?,
                        active = 1,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        json.dumps(clean_tickers),
                        telegram_chat_id or None,
                        plan,
                        now,
                        existing["id"],
                    ),
                )
                cancel_token = existing["cancel_token"]
            else:
                cancel_token = secrets.token_urlsafe(18)
                conn.execute(
                    """
                    INSERT INTO watchlists (
                        email, telegram_chat_id, tickers_json, plan,
                        cancel_token, active, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, 1, ?, ?)
                    """,
                    (
                        clean_email,
                        telegram_chat_id or None,
                        json.dumps(clean_tickers),
                        plan,
                        cancel_token,
                        now,
                        now,
                    ),
                )
        return {
            "email": clean_email,
            "tickers": clean_tickers,
            "plan": plan,
            "cancel_token": cancel_token,
            "active": True,
        }

    def cancel_watchlist(self, cancel_token: str) -> bool:
        with self.connect() as conn:
            cur = conn.execute(
                "UPDATE watchlists SET active = 0, plan = 'free', updated_at = ? WHERE cancel_token = ?",
                (utc_now_iso(), cancel_token),
            )
            return cur.rowcount > 0

    def get_active_watchlists(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM watchlists WHERE active = 1").fetchall()
        result = []
        for r in rows:
            d = dict(r)
            d["tickers"] = json.loads(d["tickers_json"])
            result.append(d)
        return result

    # ---------- Read Queries for Web UI & SEO Pages ----------

    def get_overview(self) -> dict[str, Any]:
        with self.connect() as conn:
            counts = {
                "companies": conn.execute("SELECT COUNT(*) FROM companies").fetchone()[0],
                "trials": conn.execute("SELECT COUNT(*) FROM trials").fetchone()[0],
                "phase3_trials": conn.execute(
                    "SELECT COUNT(*) FROM trials WHERE phase LIKE '%PHASE3%'"
                ).fetchone()[0],
                "signals": conn.execute("SELECT COUNT(*) FROM trial_diffs").fetchone()[0],
                "critical_high_signals": conn.execute(
                    "SELECT COUNT(*) FROM trial_diffs WHERE severity IN ('CRITICAL', 'HIGH')"
                ).fetchone()[0],
                "sec_filings": conn.execute("SELECT COUNT(*) FROM sec_filings").fetchone()[0],
                "active_watchlists": conn.execute(
                    "SELECT COUNT(*) FROM watchlists WHERE active = 1"
                ).fetchone()[0],
            }
            last_run_row = conn.execute(
                "SELECT * FROM sync_runs ORDER BY id DESC LIMIT 1"
            ).fetchone()
        return {
            "counts": counts,
            "spend": self.get_spend_summary(),
            "last_sync": dict(last_run_row) if last_run_row else None,
            "pricing": {
                "free_delay_hours": SETTINGS.free_delay_hours,
                "pro_price_usd": SETTINGS.pro_price_usd,
            },
        }

    def get_feed(
        self,
        ticker: str | None = None,
        phase: str | None = None,
        severity: str | None = None,
        direction: str | None = None,
        limit: int = 80,
    ) -> list[dict[str, Any]]:
        clauses = ["1=1"]
        params: list[Any] = []
        if ticker:
            clauses.append("d.ticker = ?")
            params.append(ticker.upper())
        if phase:
            clauses.append("t.phase LIKE ?")
            params.append(f"%{phase.upper()}%")
        if severity:
            clauses.append("d.severity = ?")
            params.append(severity.upper())
        if direction:
            clauses.append("d.catalyst_direction = ?")
            params.append(direction.upper())

        sql = f"""
            SELECT
                d.*,
                t.brief_title,
                t.phase,
                t.overall_status,
                t.enrollment_count,
                t.primary_completion_date,
                t.conditions_json,
                t.interventions_json,
                c.company_name,
                c.focus_area
            FROM trial_diffs d
            LEFT JOIN trials t ON d.nct_id = t.nct_id
            LEFT JOIN companies c ON d.ticker = c.ticker
            WHERE {' AND '.join(clauses)}
            ORDER BY
                CASE d.severity
                    WHEN 'CRITICAL' THEN 1
                    WHEN 'HIGH' THEN 2
                    WHEN 'MEDIUM' THEN 3
                    ELSE 4
                END,
                COALESCE(d.registry_date, d.detected_at) DESC,
                d.id DESC
            LIMIT ?
        """
        params.append(limit)
        with self.connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        items = []
        for row in rows:
            d = dict(row)
            d["conditions"] = json.loads(d.pop("conditions_json") or "[]")
            d["interventions"] = json.loads(d.pop("interventions_json") or "[]")
            d["ct_url"] = f"https://clinicaltrials.gov/study/{d['nct_id']}"
            items.append(d)
        return items

    def get_companies_summary(self) -> list[dict[str, Any]]:
        sql = """
            SELECT
                c.ticker,
                c.company_name,
                c.cik,
                c.focus_area,
                c.last_synced_at,
                COUNT(DISTINCT t.nct_id) AS trial_count,
                SUM(CASE WHEN t.phase LIKE '%PHASE3%' THEN 1 ELSE 0 END) AS phase3_count,
                (SELECT COUNT(*) FROM trial_diffs d WHERE d.ticker = c.ticker) AS signal_count,
                (SELECT COUNT(*) FROM sec_filings s WHERE s.ticker = c.ticker) AS sec_8k_count,
                MIN(CASE
                    WHEN t.overall_status IN ('RECRUITING', 'ACTIVE_NOT_RECRUITING', 'ENROLLING_BY_INVITATION')
                         AND t.primary_completion_date >= date('now')
                    THEN t.primary_completion_date
                    ELSE NULL
                END) AS next_catalyst_date
            FROM companies c
            LEFT JOIN trials t ON c.ticker = t.ticker
            GROUP BY c.ticker
            ORDER BY signal_count DESC, phase3_count DESC, c.ticker ASC
        """
        with self.connect() as conn:
            rows = conn.execute(sql).fetchall()
        return [dict(r) for r in rows]

    def get_ticker_detail(self, ticker: str) -> dict[str, Any] | None:
        tk = ticker.upper().strip()
        with self.connect() as conn:
            co = conn.execute("SELECT * FROM companies WHERE ticker = ?", (tk,)).fetchone()
            if not co:
                return None
            trials_rows = conn.execute(
                """
                SELECT * FROM trials
                WHERE ticker = ?
                ORDER BY last_update_post_date DESC, primary_completion_date ASC
                """,
                (tk,),
            ).fetchall()
            sec_rows = conn.execute(
                """
                SELECT * FROM sec_filings
                WHERE ticker = ?
                ORDER BY filing_date DESC
                LIMIT 10
                """,
                (tk,),
            ).fetchall()

        trials = []
        for r in trials_rows:
            d = dict(r)
            d["conditions"] = json.loads(d.pop("conditions_json") or "[]")
            d["interventions"] = json.loads(d.pop("interventions_json") or "[]")
            d["primary_outcomes"] = json.loads(d.pop("primary_outcomes_json") or "[]")
            d["ct_url"] = f"https://clinicaltrials.gov/study/{d['nct_id']}"
            trials.append(d)

        return {
            "company": dict(co),
            "trials": trials,
            "signals": self.get_feed(ticker=tk, limit=50),
            "sec_filings": [dict(r) for r in sec_rows],
        }
