"""Curated public clinical-stage biotech universe with verified ClinicalTrials.gov sponsor names and SEC CIKs."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
import requests

from config import SETTINGS


@dataclass(frozen=True)
class BiotechCompany:
    ticker: str
    company_name: str
    cik: str
    sponsor_query: str
    sponsor_aliases: tuple[str, ...]
    focus_area: str


# High-signal public clinical-stage & mid/large-cap biotech companies actively monitored by retail & institutional biotech traders.
BIOTECH_UNIVERSE: tuple[BiotechCompany, ...] = (
    BiotechCompany(
        ticker="MRNA",
        company_name="Moderna, Inc.",
        cik="0001682852",
        sponsor_query="ModernaTX",
        sponsor_aliases=("ModernaTX, Inc.", "Moderna"),
        focus_area="mRNA Vaccines & Oncology",
    ),
    BiotechCompany(
        ticker="VRTX",
        company_name="Vertex Pharmaceuticals Incorporated",
        cik="0000875320",
        sponsor_query="Vertex Pharmaceuticals",
        sponsor_aliases=("Vertex Pharmaceuticals Incorporated", "Vertex Pharmaceuticals"),
        focus_area="Cystic Fibrosis, Gene Editing & Pain",
    ),
    BiotechCompany(
        ticker="VKTX",
        company_name="Viking Therapeutics, Inc.",
        cik="0001607678",
        sponsor_query="Viking Therapeutics",
        sponsor_aliases=("Viking Therapeutics, Inc.", "Viking Therapeutics"),
        focus_area="GLP-1 / Obesity & MASH",
    ),
    BiotechCompany(
        ticker="CRSP",
        company_name="CRISPR Therapeutics AG",
        cik="0001674416",
        sponsor_query="CRISPR Therapeutics",
        sponsor_aliases=("CRISPR Therapeutics AG", "CRISPR Therapeutics"),
        focus_area="CRISPR Gene Editing",
    ),
    BiotechCompany(
        ticker="ALNY",
        company_name="Alnylam Pharmaceuticals, Inc.",
        cik="0001178670",
        sponsor_query="Alnylam Pharmaceuticals",
        sponsor_aliases=("Alnylam Pharmaceuticals", "Alnylam Pharmaceuticals, Inc."),
        focus_area="RNAi Therapeutics",
    ),
    BiotechCompany(
        ticker="SRPT",
        company_name="Sarepta Therapeutics, Inc.",
        cik="0000873303",
        sponsor_query="Sarepta Therapeutics",
        sponsor_aliases=("Sarepta Therapeutics, Inc.", "Sarepta Therapeutics"),
        focus_area="DMD & Rare Neuromuscular Gene Therapy",
    ),
    BiotechCompany(
        ticker="NTLA",
        company_name="Intellia Therapeutics, Inc.",
        cik="0001652130",
        sponsor_query="Intellia Therapeutics",
        sponsor_aliases=("Intellia Therapeutics", "Intellia Therapeutics, Inc."),
        focus_area="In Vivo CRISPR Gene Editing",
    ),
    BiotechCompany(
        ticker="BEAM",
        company_name="Beam Therapeutics Inc.",
        cik="0001745999",
        sponsor_query="Beam Therapeutics",
        sponsor_aliases=("Beam Therapeutics Inc.", "Beam Therapeutics"),
        focus_area="Base Editing",
    ),
    BiotechCompany(
        ticker="ARWR",
        company_name="Arrowhead Pharmaceuticals, Inc.",
        cik="0000879407",
        sponsor_query="Arrowhead Pharmaceuticals",
        sponsor_aliases=("Arrowhead Pharmaceuticals", "Arrowhead Pharmaceuticals, Inc."),
        focus_area="RNAi Cardiometabolic & Pulmonary",
    ),
    BiotechCompany(
        ticker="IONS",
        company_name="Ionis Pharmaceuticals, Inc.",
        cik="0000874015",
        sponsor_query="Ionis Pharmaceuticals",
        sponsor_aliases=("Ionis Pharmaceuticals, Inc.", "Ionis Pharmaceuticals"),
        focus_area="Antisense Oligonucleotides",
    ),
    BiotechCompany(
        ticker="NBIX",
        company_name="Neurocrine Biosciences, Inc.",
        cik="0000914475",
        sponsor_query="Neurocrine Biosciences",
        sponsor_aliases=("Neurocrine Biosciences", "Neurocrine Biosciences, Inc."),
        focus_area="Neurology & Neuropsychiatry",
    ),
    BiotechCompany(
        ticker="BBIO",
        company_name="BridgeBio Pharma, Inc.",
        cik="0001743881",
        sponsor_query="BridgeBio",
        sponsor_aliases=("BridgeBio", "BridgeBio Pharma", "Eidos Therapeutics", "QED Therapeutics"),
        focus_area="Genetic Diseases & ATTR Cardiomyopathy",
    ),
    BiotechCompany(
        ticker="MDGL",
        company_name="Madrigal Pharmaceuticals, Inc.",
        cik="0001157601",
        sponsor_query="Madrigal Pharmaceuticals",
        sponsor_aliases=("Madrigal Pharmaceuticals, Inc.", "Madrigal Pharmaceuticals"),
        focus_area="MASH / Liver Disease",
    ),
    BiotechCompany(
        ticker="SMMT",
        company_name="Summit Therapeutics Inc.",
        cik="0001599298",
        sponsor_query="Summit Therapeutics",
        sponsor_aliases=("Summit Therapeutics", "Summit Therapeutics Inc."),
        focus_area="Bispecific Immuno-Oncology",
    ),
    BiotechCompany(
        ticker="RVMD",
        company_name="Revolution Medicines, Inc.",
        cik="0001628171",
        sponsor_query="Revolution Medicines",
        sponsor_aliases=("Revolution Medicines, Inc.", "Revolution Medicines"),
        focus_area="RAS(ON) Precision Oncology",
    ),
    BiotechCompany(
        ticker="INSM",
        company_name="Insmed Incorporated",
        cik="0001104506",
        sponsor_query="Insmed",
        sponsor_aliases=("Insmed Incorporated", "Insmed"),
        focus_area="Rare Pulmonary & Inflammatory Diseases",
    ),
    BiotechCompany(
        ticker="BIIB",
        company_name="Biogen Inc.",
        cik="0000875045",
        sponsor_query="Biogen",
        sponsor_aliases=("Biogen", "Biogen Inc.", "Biogen MA Inc."),
        focus_area="Alzheimer's, Neurology & Immunology",
    ),
    BiotechCompany(
        ticker="REGN",
        company_name="Regeneron Pharmaceuticals, Inc.",
        cik="0000872589",
        sponsor_query="Regeneron Pharmaceuticals",
        sponsor_aliases=("Regeneron Pharmaceuticals", "Regeneron Pharmaceuticals, Inc."),
        focus_area="Immunology, Ophthalmology & Oncology",
    ),
    BiotechCompany(
        ticker="EXEL",
        company_name="Exelixis, Inc.",
        cik="0000939767",
        sponsor_query="Exelixis",
        sponsor_aliases=("Exelixis", "Exelixis, Inc."),
        focus_area="Targeted Oncology",
    ),
    BiotechCompany(
        ticker="PCVX",
        company_name="Vaxcyte, Inc.",
        cik="0001649094",
        sponsor_query="Vaxcyte",
        sponsor_aliases=("Vaxcyte, Inc.", "Vaxcyte"),
        focus_area="Next-Gen Conjugate Vaccines",
    ),
)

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
