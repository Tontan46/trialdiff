"""Clinical impact analyzer combining deterministic medical-literacy rules ($0 cost)
with optional spend-capped Gemini Flash-Lite structured JSON refinement.
"""

from __future__ import annotations

import json
import logging
from datetime import date, datetime
from typing import Any

from config import SETTINGS
from database import Database

log = logging.getLogger("trialdiff.analyzer")

DISCLAIMER_SHORT = "Factual registry summary for informational purposes only; not medical or investment advice."


def parse_ct_date(raw: str | None) -> date | None:
    """Parse ClinicalTrials.gov YYYY-MM-DD or YYYY-MM dates into a date object."""
    if not raw:
        return None
    text = raw.strip()
    for fmt in ("%Y-%m-%d", "%Y-%m", "%Y"):
        try:
            dt = datetime.strptime(text, fmt)
            return dt.date()
        except ValueError:
            continue
    return None


def days_between(old_str: str | None, new_str: str | None) -> int | None:
    d1 = parse_ct_date(old_str)
    d2 = parse_ct_date(new_str)
    if not d1 or not d2:
        return None
    return (d2 - d1).days


def _primary_drug_label(trial: dict[str, Any]) -> str:
    interventions = trial.get("interventions") or []
    for item in interventions:
        name = (item.get("name") if isinstance(item, dict) else str(item)) or ""
        if name and "placebo" not in name.lower():
            return name[:60]
    conditions = trial.get("conditions") or []
    return (conditions[0] if conditions else trial.get("nct_id", "Study"))[:60]


def _condition_label(trial: dict[str, Any]) -> str:
    conditions = trial.get("conditions") or []
    return ", ".join(conditions[:2]) if conditions else "unspecified indication"


def analyze_snapshot_diff(
    old_trial: dict[str, Any],
    new_trial: dict[str, Any],
    db: Database | None = None,
) -> list[dict[str, Any]]:
    """Compare previous vs. current ClinicalTrials.gov snapshots and emit clinically meaningful diffs."""
    diffs: list[dict[str, Any]] = []
    nct_id = new_trial["nct_id"]
    ticker = new_trial["ticker"]
    phase = new_trial.get("phase") or "PHASE2/3"
    drug = _primary_drug_label(new_trial)
    cond = _condition_label(new_trial)
    reg_date = new_trial.get("last_update_post_date") or ""
    is_pivotal = "PHASE3" in phase.upper()

    # 1. Overall Status Change
    old_status = (old_trial.get("overall_status") or "").upper()
    new_status = (new_trial.get("overall_status") or "").upper()
    if old_status and new_status and old_status != new_status:
        why = (new_trial.get("why_stopped") or "").strip()
        if new_status in ("TERMINATED", "SUSPENDED", "WITHDRAWN"):
            severity = "CRITICAL"
            direction = "BEARISH_RISK"
            reason_txt = f" Stated reason: '{why}'." if why else " No formal whyStopped text posted yet."
            headline = f"${ticker} {phase} {drug} trial {new_status.title()} ({nct_id})"
            summary = (
                f"Trial status shifted from {old_status} to {new_status} in {cond}.{reason_txt} "
                "In pivotal or mid-stage studies, an early halt typically signals safety, futility, "
                "strategic deprioritization, or severe accrual failure and warrants cross-checking SEC 8-K disclosures."
            )
        elif new_status == "ACTIVE_NOT_RECRUITING" and old_status in ("RECRUITING", "NOT_YET_RECRUITING"):
            severity = "HIGH" if is_pivotal else "MEDIUM"
            direction = "BULLISH_SIGNAL"
            headline = f"${ticker} {phase} {drug} completed enrollment ({nct_id})"
            summary = (
                f"Status transitioned from {old_status} to ACTIVE_NOT_RECRUITING in {cond} "
                f"(enrollment: {new_trial.get('enrollment_count') or 'N/A'}). "
                "Completion of accrual locks the follow-up clock toward primary endpoint maturation and top-line readout."
            )
        elif new_status == "COMPLETED":
            severity = "HIGH"
            direction = "BULLISH_SIGNAL"
            headline = f"${ticker} {phase} {drug} marked COMPLETED ({nct_id})"
            summary = (
                f"Status updated from {old_status} to COMPLETED in {cond}. "
                "Registry completion typically precedes database lock, top-line press releases, "
                "or peer-reviewed / medical-conference data presentation."
            )
        else:
            severity = "MEDIUM"
            direction = "NEUTRAL_WATCH"
            headline = f"${ticker} {phase} {drug} status changed to {new_status} ({nct_id})"
            summary = (
                f"Overall registry status shifted from {old_status} to {new_status} for {drug} in {cond}."
            )

        diffs.append(
            _maybe_refine_with_gemini(
                {
                    "nct_id": nct_id,
                    "ticker": ticker,
                    "event_source": "SNAPSHOT_DIFF",
                    "diff_type": "STATUS_CHANGE",
                    "severity": severity,
                    "field_changed": "overall_status",
                    "old_value": old_status,
                    "new_value": new_status,
                    "clinical_headline": headline,
                    "clinical_summary": summary,
                    "catalyst_direction": direction,
                    "summary_source": "deterministic",
                    "registry_date": reg_date,
                    "dedupe_key": f"diff:{nct_id}:status:{old_status}->{new_status}:{reg_date}",
                },
                new_trial,
                db,
            )
        )

    # 2. Primary Completion Date Shift
    old_pcd = old_trial.get("primary_completion_date")
    new_pcd = new_trial.get("primary_completion_date")
    if old_pcd and new_pcd and old_pcd != new_pcd:
        delta = days_between(old_pcd, new_pcd)
        if delta is not None and abs(delta) >= 25:
            months = round(abs(delta) / 30.4, 1)
            if delta > 0:
                severity = "CRITICAL" if (is_pivotal and delta >= 120) else ("HIGH" if delta >= 60 else "MEDIUM")
                direction = "BEARISH_RISK"
                headline = f"${ticker} {phase} {drug} primary readout pushed back ~{months} mos ({nct_id})"
                summary = (
                    f"Primary Completion Date shifted later from {old_pcd} to {new_pcd} (+{delta} days) in {cond}. "
                    "Silent PCD delays frequently reflect slower site enrollment, lower-than-expected event accrual "
                    "(in event-driven trials), or protocol amendments extending follow-up."
                )
            else:
                severity = "HIGH" if (is_pivotal and abs(delta) >= 60) else "MEDIUM"
                direction = "BULLISH_SIGNAL"
                headline = f"${ticker} {phase} {drug} primary readout pulled forward ~{months} mos ({nct_id})"
                summary = (
                    f"Primary Completion Date moved earlier from {old_pcd} to {new_pcd} ({delta} days) in {cond}. "
                    "Pulled-forward timelines often indicate faster patient recruitment or quicker event accumulation "
                    "bringing the catalyst window closer."
                )

            diffs.append(
                _maybe_refine_with_gemini(
                    {
                        "nct_id": nct_id,
                        "ticker": ticker,
                        "event_source": "SNAPSHOT_DIFF",
                        "diff_type": "PRIMARY_COMPLETION_SHIFT",
                        "severity": severity,
                        "field_changed": "primary_completion_date",
                        "old_value": old_pcd,
                        "new_value": new_pcd,
                        "clinical_headline": headline,
                        "clinical_summary": summary,
                        "catalyst_direction": direction,
                        "summary_source": "deterministic",
                        "registry_date": reg_date,
                        "dedupe_key": f"diff:{nct_id}:pcd:{old_pcd}->{new_pcd}:{reg_date}",
                    },
                    new_trial,
                    db,
                )
            )

    # 3. Enrollment Size Revision (>12% swing and >= 15 participants)
    old_enr = old_trial.get("enrollment_count")
    new_enr = new_trial.get("enrollment_count")
    if isinstance(old_enr, int) and isinstance(new_enr, int) and old_enr > 0 and new_enr != old_enr:
        pct = ((new_enr - old_enr) / old_enr) * 100.0
        if abs(pct) >= 12.0 and abs(new_enr - old_enr) >= 15:
            if pct < 0:
                severity = "HIGH" if (is_pivotal or pct <= -25.0) else "MEDIUM"
                direction = "BEARISH_RISK"
                headline = f"${ticker} {phase} {drug} enrollment cut {pct:.0f}% ({old_enr} -> {new_enr})"
                summary = (
                    f"Target/actual sample size decreased from {old_enr} to {new_enr} ({pct:.1f}%) in {cond}. "
                    "Material enrollment reductions can reduce statistical power to detect the primary endpoint "
                    "unless driven by an early efficacy stop or biomarker-enriched cohort tightening."
                )
            else:
                severity = "HIGH" if (is_pivotal and pct >= 25.0) else "MEDIUM"
                direction = "NEUTRAL_WATCH"
                headline = f"${ticker} {phase} {drug} enrollment expanded +{pct:.0f}% ({old_enr} -> {new_enr})"
                summary = (
                    f"Sample size increased from {old_enr} to {new_enr} (+{pct:.1f}%) in {cond}. "
                    "In clinical trials, sample-size re-estimation can signal either commercial/registrational "
                    "cohort expansion or an interim blinded variance adjustment to preserve statistical power."
                )

            diffs.append(
                _maybe_refine_with_gemini(
                    {
                        "nct_id": nct_id,
                        "ticker": ticker,
                        "event_source": "SNAPSHOT_DIFF",
                        "diff_type": "ENROLLMENT_REVISION",
                        "severity": severity,
                        "field_changed": "enrollment_count",
                        "old_value": str(old_enr),
                        "new_value": str(new_enr),
                        "clinical_headline": headline,
                        "clinical_summary": summary,
                        "catalyst_direction": direction,
                        "summary_source": "deterministic",
                        "registry_date": reg_date,
                        "dedupe_key": f"diff:{nct_id}:enr:{old_enr}->{new_enr}:{reg_date}",
                    },
                    new_trial,
                    db,
                )
            )

    # 4. Primary Endpoint / Outcome Measure Amendment
    old_outcomes = old_trial.get("primary_outcomes")
    if isinstance(old_outcomes, str):
        old_outcomes = json.loads(old_outcomes)
    old_measures = [o.get("measure", "").strip() for o in (old_outcomes or []) if isinstance(o, dict)]
    new_measures = [
        o.get("measure", "").strip() for o in (new_trial.get("primary_outcomes") or []) if isinstance(o, dict)
    ]
    if old_measures and new_measures and old_measures != new_measures:
        severity = "CRITICAL" if is_pivotal else "HIGH"
        headline = f"${ticker} {phase} {drug} primary endpoint amended ({nct_id})"
        summary = (
            f"Primary outcome wording changed in {cond}. Previous primary measure: '{old_measures[0][:110]}'. "
            f"Updated primary measure: '{new_measures[0][:110]}'. "
            "Protocol amendments altering primary endpoints mid-trial are among the highest-signal regulatory events "
            "and should be checked for FDA alignment or surrogate-endpoint substitution."
        )
        diffs.append(
            _maybe_refine_with_gemini(
                {
                    "nct_id": nct_id,
                    "ticker": ticker,
                    "event_source": "SNAPSHOT_DIFF",
                    "diff_type": "PRIMARY_ENDPOINT_AMENDMENT",
                    "severity": severity,
                    "field_changed": "primary_outcomes",
                    "old_value": old_measures[0][:180],
                    "new_value": new_measures[0][:180],
                    "clinical_headline": headline,
                    "clinical_summary": summary,
                    "catalyst_direction": "BEARISH_RISK",
                    "summary_source": "deterministic",
                    "registry_date": reg_date,
                    "dedupe_key": f"diff:{nct_id}:endpoint:{reg_date}:{hash(tuple(new_measures))}",
                },
                new_trial,
                db,
            )
        )

    return diffs


def build_initial_registry_signal(
    trial: dict[str, Any],
    reference_today: date | None = None,
    db: Database | None = None,
) -> dict[str, Any] | None:
    """When indexing a trial for the first time, surface genuinely notable, recently updated
    ClinicalTrials.gov registry events (strictly factual, no synthetic diffs).
    """
    today = reference_today or date.today()
    reg_date_str = trial.get("last_update_post_date")
    reg_dt = parse_ct_date(reg_date_str)
    if not reg_dt:
        return None
    age_days = (today - reg_dt).days
    if age_days > 120:
        return None

    status = (trial.get("overall_status") or "").upper()
    phase = trial.get("phase") or "PHASE2"
    is_pivotal = "PHASE3" in phase.upper()
    pcd_str = trial.get("primary_completion_date")
    pcd_dt = parse_ct_date(pcd_str)
    days_to_pcd = (pcd_dt - today).days if pcd_dt else None
    nct_id = trial["nct_id"]
    ticker = trial["ticker"]
    drug = _primary_drug_label(trial)
    cond = _condition_label(trial)
    enr = trial.get("enrollment_count")

    # Priority 1: Recently updated TERMINATED / SUSPENDED / WITHDRAWN study
    if status in ("TERMINATED", "SUSPENDED", "WITHDRAWN"):
        why = (trial.get("why_stopped") or "").strip()
        why_note = f" Registry whyStopped note: '{why}'." if why else ""
        return _maybe_refine_with_gemini(
            {
                "nct_id": nct_id,
                "ticker": ticker,
                "event_source": "LIVE_REGISTRY_UPDATE",
                "diff_type": "HALTED_TRIAL_ALERT",
                "severity": "CRITICAL" if is_pivotal else "HIGH",
                "field_changed": "overall_status",
                "old_value": None,
                "new_value": status,
                "clinical_headline": f"${ticker} {phase} {drug} listed {status} (updated {reg_date_str})",
                "clinical_summary": (
                    f"ClinicalTrials.gov record for {drug} in {cond} was posted/updated on {reg_date_str} "
                    f"with status {status} (N={enr or 'N/A'}).{why_note} "
                    "Review clinical rationale and companion SEC 8-K filings for pipeline impact."
                ),
                "catalyst_direction": "BEARISH_RISK",
                "summary_source": "deterministic",
                "registry_date": reg_date_str,
                "dedupe_key": f"init:{nct_id}:halted:{reg_date_str}",
            },
            trial,
            db,
        )

    # Priority 2: Active, enrollment-finished trial with approaching primary readout (<= 365 days)
    if status == "ACTIVE_NOT_RECRUITING" and days_to_pcd is not None and -60 <= days_to_pcd <= 400:
        severity = "HIGH" if is_pivotal else "MEDIUM"
        return _maybe_refine_with_gemini(
            {
                "nct_id": nct_id,
                "ticker": ticker,
                "event_source": "LIVE_REGISTRY_UPDATE",
                "diff_type": "READOUT_WINDOW_WATCH",
                "severity": severity,
                "field_changed": "primary_completion_date",
                "old_value": None,
                "new_value": f"{pcd_str} ({status})",
                "clinical_headline": f"${ticker} {phase} {drug} fully enrolled; primary completion {pcd_str}",
                "clinical_summary": (
                    f"Updated {reg_date_str}: {drug} ({cond}) is ACTIVE_NOT_RECRUITING (N={enr or 'N/A'}) "
                    f"with Primary Completion Date {pcd_str}. Enrollment completion places this study in "
                    "the follow-up and data-maturation window ahead of top-line readout."
                ),
                "catalyst_direction": "BULLISH_SIGNAL",
                "summary_source": "deterministic",
                "registry_date": reg_date_str,
                "dedupe_key": f"init:{nct_id}:readout:{reg_date_str}:{pcd_str}",
            },
            trial,
            db,
        )

    # Priority 3: Recently posted COMPLETED Phase 2/3 trial (within last 45 days)
    if status == "COMPLETED" and age_days <= 45:
        return _maybe_refine_with_gemini(
            {
                "nct_id": nct_id,
                "ticker": ticker,
                "event_source": "LIVE_REGISTRY_UPDATE",
                "diff_type": "RECENT_COMPLETION",
                "severity": "HIGH" if is_pivotal else "MEDIUM",
                "field_changed": "overall_status",
                "old_value": None,
                "new_value": f"COMPLETED ({reg_date_str})",
                "clinical_headline": f"${ticker} {phase} {drug} completed — registry updated {reg_date_str}",
                "clinical_summary": (
                    f"Study {nct_id} evaluating {drug} in {cond} (N={enr or 'N/A'}) updated its "
                    f"ClinicalTrials.gov record on {reg_date_str} as COMPLETED (primary completion {pcd_str or 'N/A'}). "
                    "Monitor upcoming medical congresses and SEC filings for full dataset readout."
                ),
                "catalyst_direction": "BULLISH_SIGNAL",
                "summary_source": "deterministic",
                "registry_date": reg_date_str,
                "dedupe_key": f"init:{nct_id}:completed:{reg_date_str}",
            },
            trial,
            db,
        )

    # Priority 4: Very fresh (< 21 days) Phase 2/3 recruiting registry update
    if status == "RECRUITING" and age_days <= 21 and (is_pivotal or (days_to_pcd is not None and days_to_pcd <= 540)):
        return _maybe_refine_with_gemini(
            {
                "nct_id": nct_id,
                "ticker": ticker,
                "event_source": "LIVE_REGISTRY_UPDATE",
                "diff_type": "FRESH_PROTOCOL_UPDATE",
                "severity": "MEDIUM" if is_pivotal else "LOW",
                "field_changed": "last_update_post_date",
                "old_value": None,
                "new_value": f"{reg_date_str} (PCD: {pcd_str or 'TBD'})",
                "clinical_headline": f"${ticker} {phase} {drug} registry refreshed on {reg_date_str}",
                "clinical_summary": (
                    f"Active {phase} trial in {cond} (N={enr or 'N/A'}, PCD {pcd_str or 'TBD'}) posted a fresh "
                    f"ClinicalTrials.gov update on {reg_date_str}. Baseline snapshot locked — subsequent silent "
                    "date, enrollment, or endpoint changes will now trigger automatic diffs."
                ),
                "catalyst_direction": "NEUTRAL_WATCH",
                "summary_source": "deterministic",
                "registry_date": reg_date_str,
                "dedupe_key": f"init:{nct_id}:fresh:{reg_date_str}",
            },
            trial,
            db,
        )

    return None


def _maybe_refine_with_gemini(
    event: dict[str, Any],
    trial: dict[str, Any],
    db: Database | None,
) -> dict[str, Any]:
    """Optionally refine high-severity signals via Gemini Interactions API (`gemini-3.5-flash-lite`)
    ONLY if GEMINI_API_KEY is configured AND strictly within daily/monthly USD hard caps.
    """
    if not SETTINGS.gemini_api_key or db is None:
        return event
    if event["severity"] not in ("CRITICAL", "HIGH"):
        return event
    if not db.can_spend_llm(estimated_call_usd=0.002):
        log.warning("Hard spend guardrail active — skipping Gemini refinement for %s", event["nct_id"])
        return event

    try:
        from google import genai  # Official google-genai SDK >= 3.5.0

        client = genai.Client(api_key=SETTINGS.gemini_api_key)
        prompt = (
            f"Ticker: {event['ticker']} | Study: {event['nct_id']} | Phase: {trial.get('phase')}\n"
            f"Title: {trial.get('brief_title')}\n"
            f"Conditions: {', '.join(trial.get('conditions') or [])}\n"
            f"Diff Type: {event['diff_type']} | Field: {event['field_changed']}\n"
            f"Old: {event.get('old_value')} -> New: {event.get('new_value')}\n"
            f"Enrollment: {trial.get('enrollment_count')} | PCD: {trial.get('primary_completion_date')}\n"
            f"Why Stopped: {trial.get('why_stopped') or 'None'}\n"
            f"Draft deterministic note: {event['clinical_summary']}"
        )
        interaction = client.interactions.create(
            model=SETTINGS.gemini_model,
            store=False,
            system_instruction=(
                "You are a clinical-trial research analyst with medical training summarizing factual "
                "ClinicalTrials.gov registry updates for biotech researchers. Be concise (2-3 sentences), "
                "clinically accurate, strictly factual, and NEVER give buy/sell investment advice or "
                "patient medical advice."
            ),
            input=prompt,
            response_format={
                "type": "text",
                "mime_type": "application/json",
                "schema": {
                    "type": "object",
                    "properties": {
                        "clinical_headline": {"type": "string"},
                        "clinical_summary": {"type": "string"},
                    },
                    "required": ["clinical_headline", "clinical_summary"],
                },
            },
        )
        parsed = json.loads(interaction.output_text or "{}")
        usage = getattr(interaction, "usage", None)
        in_tok = int(getattr(usage, "total_input_tokens", 0) or 350)
        out_tok = int(getattr(usage, "total_output_tokens", 0) or 120)
        est_usd = (
            (in_tok / 1_000_000.0) * SETTINGS.est_input_usd_per_1m
            + (out_tok / 1_000_000.0) * SETTINGS.est_output_usd_per_1m
        )
        db.record_llm_spend(
            provider="google-genai",
            model=SETTINGS.gemini_model,
            input_tokens=in_tok,
            output_tokens=out_tok,
            estimated_usd=round(est_usd, 6),
            nct_id=event["nct_id"],
        )
        if parsed.get("clinical_headline") and parsed.get("clinical_summary"):
            event["clinical_headline"] = str(parsed["clinical_headline"])[:180]
            event["clinical_summary"] = str(parsed["clinical_summary"])[:700]
            event["summary_source"] = "gemini"
    except Exception as exc:
        log.warning("Gemini refinement failed cleanly (falling back to deterministic): %s", exc)
    return event
