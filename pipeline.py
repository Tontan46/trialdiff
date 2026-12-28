"""Live ClinicalTrials.gov API v2 + SEC EDGAR 8-K ingestion and snapshot diff pipeline.

Run directly (`python pipeline.py`) for 24/7 cron automation (e.g. GitHub Actions at $0/month).
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from typing import Any
import requests

from clinical_analyzer import analyze_snapshot_diff, build_initial_registry_signal
from config import SETTINGS
from database import Database
from notifier import dispatch_watchlist_alerts, notify_admin_exception
from tickers import BIOTECH_UNIVERSE, BiotechCompany, sponsor_matches_company

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
log = logging.getLogger("trialdiff.pipeline")

CT_API_URL = "https://clinicaltrials.gov/api/v2/studies"
_SESSION = requests.Session()


def _request_json_with_retries(
    url: str,
    headers: dict[str, str],
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Bounded retry wrapper using keep-alive pooling (strictly enforces SETTINGS.max_retries)."""
    last_exc: Exception | None = None
    for attempt in range(SETTINGS.max_retries + 1):
        try:
            resp = _SESSION.get(
                url,
                headers=headers,
                params=params,
                timeout=SETTINGS.http_timeout_sec,
            )
            if resp.status_code == 429:
                time.sleep(1.5 * (attempt + 1))
                continue
            resp.raise_for_status()
            return resp.json()
        except Exception as exc:
            last_exc = exc
            if attempt < SETTINGS.max_retries:
                time.sleep(0.8 * (attempt + 1))
    assert last_exc is not None
    raise last_exc


def normalize_ct_study(raw_study: dict[str, Any], company: BiotechCompany) -> dict[str, Any] | None:
    """Extract normalized, clinically relevant fields from a ClinicalTrials.gov API v2 study object."""
    ps = raw_study.get("protocolSection") or {}
    ident = ps.get("identificationModule") or {}
    status_mod = ps.get("statusModule") or {}
    sponsor_mod = ps.get("sponsorCollaboratorsModule") or {}
    design_mod = ps.get("designModule") or {}
    cond_mod = ps.get("conditionsModule") or {}
    arms_mod = ps.get("armsInterventionsModule") or {}
    outcomes_mod = ps.get("outcomesModule") or {}

    nct_id = ident.get("nctId")
    lead_sponsor = (sponsor_mod.get("leadSponsor") or {}).get("name", "")
    if not nct_id or not sponsor_matches_company(lead_sponsor, company):
        return None

    phases_list = design_mod.get("phases") or []
    phase_str = "/".join(phases_list) if phases_list else "NA"
    # Keep Phase 2, Phase 2/3, and Phase 3 interventional catalysts
    if not any(p in ("PHASE2", "PHASE3") for p in phases_list):
        return None

    enr_info = design_mod.get("enrollmentInfo") or {}
    pcd_struct = status_mod.get("primaryCompletionDateStruct") or {}
    cd_struct = status_mod.get("completionDateStruct") or {}
    upd_struct = status_mod.get("lastUpdatePostDateStruct") or {}

    interventions = [
        {"type": iv.get("type", ""), "name": iv.get("name", "")}
        for iv in (arms_mod.get("interventions") or [])
        if iv.get("name")
    ]
    primary_outcomes = [
        {"measure": o.get("measure", ""), "timeFrame": o.get("timeFrame", "")}
        for o in (outcomes_mod.get("primaryOutcomes") or [])
        if o.get("measure")
    ]

    normalized = {
        "nct_id": nct_id,
        "ticker": company.ticker,
        "lead_sponsor": lead_sponsor,
        "brief_title": ident.get("briefTitle") or ident.get("officialTitle") or nct_id,
        "phase": phase_str,
        "overall_status": status_mod.get("overallStatus") or "UNKNOWN",
        "enrollment_count": enr_info.get("count"),
        "enrollment_type": enr_info.get("type"),
        "primary_completion_date": pcd_struct.get("date"),
        "primary_completion_type": pcd_struct.get("type"),
        "completion_date": cd_struct.get("date"),
        "last_update_post_date": upd_struct.get("date"),
        "conditions": cond_mod.get("conditions") or [],
        "interventions": interventions,
        "primary_outcomes": primary_outcomes,
        "why_stopped": status_mod.get("whyStopped"),
    }

    hash_payload = json.dumps(
        {
            "overall_status": normalized["overall_status"],
            "enrollment_count": normalized["enrollment_count"],
            "primary_completion_date": normalized["primary_completion_date"],
            "completion_date": normalized["completion_date"],
            "primary_outcomes": normalized["primary_outcomes"],
            "why_stopped": normalized["why_stopped"],
            "last_update_post_date": normalized["last_update_post_date"],
        },
        sort_keys=True,
    )
    normalized["snapshot_hash"] = hashlib.sha256(hash_payload.encode("utf-8")).hexdigest()[:24]
    return normalized


def fetch_company_trials(company: BiotechCompany) -> list[dict[str, Any]]:
    """Query live ClinicalTrials.gov v2 for a company's most recently updated Phase 2/3 studies."""
    params = {
        "query.spons": company.sponsor_query,
        "filter.advanced": "AREA[Phase](PHASE2 OR PHASE3)",
        "sort": "LastUpdatePostDate:desc",
        "pageSize": SETTINGS.max_studies_per_company,
    }
    data = _request_json_with_retries(
        CT_API_URL,
        headers={"User-Agent": SETTINGS.ct_user_agent, "Accept": "application/json"},
        params=params,
    )
    results: list[dict[str, Any]] = []
    for raw in data.get("studies") or []:
        norm = normalize_ct_study(raw, company)
        if norm:
            results.append(norm)
    return results


def fetch_company_sec_8ks(company: BiotechCompany, max_filings: int = 5) -> list[dict[str, Any]]:
    """Fetch recent real SEC EDGAR 8-K filings for a biotech company via data.sec.gov."""
    cik_padded = company.cik.zfill(10)
    url = f"https://data.sec.gov/submissions/CIK{cik_padded}.json"
    data = _request_json_with_retries(
        url,
        headers={"User-Agent": SETTINGS.sec_user_agent, "Accept": "application/json"},
    )
    recent = (data.get("filings") or {}).get("recent") or {}
    forms = recent.get("form") or []
    dates = recent.get("filingDate") or []
    acc_nums = recent.get("accessionNumber") or []
    primary_docs = recent.get("primaryDocument") or []
    descriptions = recent.get("primaryDocDescription") or []

    cik_int = str(int(cik_padded))
    filings: list[dict[str, Any]] = []
    for i, form in enumerate(forms):
        if form not in ("8-K", "8-K/A", "10-Q", "10-K"):
            continue
        if form != "8-K" and len(filings) >= 3:
            continue
        acc = acc_nums[i]
        acc_clean = acc.replace("-", "")
        doc = primary_docs[i] if i < len(primary_docs) else ""
        sec_url = f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{acc_clean}/{doc}"
        desc = (descriptions[i] if i < len(descriptions) else "") or f"SEC Form {form}"
        filings.append(
            {
                "accession_number": acc,
                "ticker": company.ticker,
                "form_type": form,
                "filing_date": dates[i],
                "description": desc,
                "sec_url": sec_url,
            }
        )
        if len(filings) >= max_filings:
            break
    return filings


def run_sync(
    db: Database | None = None,
    tickers: list[str] | None = None,
    include_sec: bool = True,
) -> dict[str, Any]:
    """Execute one full, circuit-breaker-protected sync cycle across the biotech universe."""
    db = db or Database()
    run_id = db.start_sync_run()
    spend_before = db.get_spend_summary()

    selected = [
        c for c in BIOTECH_UNIVERSE if not tickers or c.ticker in {t.upper() for t in tickers}
    ]

    companies_checked = 0
    companies_failed = 0
    trials_fetched = 0
    diffs_inserted = 0
    sec_inserted = 0
    new_signals: list[dict[str, Any]] = []
    errors: list[str] = []
    circuit_tripped = False

    for company in selected:
        companies_checked += 1
        try:
            studies = fetch_company_trials(company)
            trials_fetched += len(studies)
            for study in studies:
                prev = db.get_trial(study["nct_id"])
                if prev is not None:
                    # True snapshot diff against stored prior state
                    if prev["snapshot_hash"] != study["snapshot_hash"]:
                        diffs = analyze_snapshot_diff(prev, study, db=db)
                        for diff in diffs:
                            if db.insert_diff(diff):
                                diffs_inserted += 1
                                new_signals.append(diff)
                else:
                    # First-time index: surface genuinely recent/notable ClinicalTrials.gov updates
                    init_sig = build_initial_registry_signal(study, db=db)
                    if init_sig and db.insert_diff(init_sig):
                        diffs_inserted += 1
                        new_signals.append(init_sig)
                db.upsert_trial(study)

            if include_sec:
                try:
                    filings = fetch_company_sec_8ks(company, max_filings=4)
                    for filing in filings:
                        if db.upsert_sec_filing(filing):
                            sec_inserted += 1
                    time.sleep(0.14)  # Respect SEC EDGAR 10 req/sec fair-access ceiling
                except Exception as sec_exc:
                    log.warning("SEC 8-K fetch skipped for %s: %s", company.ticker, sec_exc)

            db.touch_company_synced(company.ticker)
        except Exception as exc:
            companies_failed += 1
            err_msg = f"{company.ticker}: {exc}"
            errors.append(err_msg)
            log.error("Company sync error (%s)", err_msg)

            # Error-rate kill switch: halt run if upstream API appears unhealthy
            if companies_checked >= 4 and (companies_failed / companies_checked) > SETTINGS.error_rate_kill_switch:
                circuit_tripped = True
                notify_admin_exception(
                    f"Sync circuit breaker tripped ({companies_failed}/{companies_checked} failed). Last error: {err_msg}"
                )
                break

    spend_after = db.get_spend_summary()
    run_llm_calls = spend_after["monthly_calls"] - spend_before["monthly_calls"]
    run_usd = round(spend_after["monthly_usd"] - spend_before["monthly_usd"], 6)

    status = "CIRCUIT_OPEN" if circuit_tripped else ("SUCCESS" if companies_failed == 0 else "PARTIAL")
    db.finish_sync_run(
        run_id=run_id,
        status=status,
        companies_checked=companies_checked,
        trials_fetched=trials_fetched,
        diffs_detected=diffs_inserted,
        sec_filings_fetched=sec_inserted,
        llm_calls=max(0, run_llm_calls),
        estimated_usd=max(0.0, run_usd),
        error_message="; ".join(errors[:5]) if errors else None,
    )

    alerts_sent = dispatch_watchlist_alerts(db, new_signals)
    summary = {
        "run_id": run_id,
        "status": status,
        "companies_checked": companies_checked,
        "companies_failed": companies_failed,
        "trials_fetched": trials_fetched,
        "signals_added": diffs_inserted,
        "sec_filings_added": sec_inserted,
        "llm_calls": max(0, run_llm_calls),
        "estimated_usd": max(0.0, run_usd),
        "alerts_sent": alerts_sent,
    }
    log.info("Sync completed: %s", summary)
    return summary


if __name__ == "__main__":
    result = run_sync()
    print(json.dumps(result, indent=2))
