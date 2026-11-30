"""Generates the synthetic SwissLife v1 SQLite (`data/swisslife_v1.sqlite`) and the scenario overrides.

Uses EXACTLY the `CREATE TABLE contracts` from `reference/extract.py` (copied below and
verified by `tests/test_infra.py`). The contract excerpts stay in their original language (DE/FR).
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SCHEMA = """
CREATE TABLE IF NOT EXISTS contracts (
    doc_id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    language TEXT NOT NULL,
    provider_value TEXT,
    provider_excerpt TEXT,
    provider_page INTEGER,
    contract_type_value TEXT,
    contract_type_excerpt TEXT,
    contract_type_page INTEGER,
    monthly_cost_amount REAL,
    monthly_cost_currency TEXT,
    monthly_cost_excerpt TEXT,
    monthly_cost_page INTEGER,
    start_date_value TEXT,
    start_date_excerpt TEXT,
    start_date_page INTEGER,
    minimum_duration_months_value INTEGER,
    minimum_duration_months_excerpt TEXT,
    minimum_duration_months_page INTEGER,
    notice_period_value INTEGER,
    notice_period_unit TEXT,
    notice_period_excerpt TEXT,
    notice_period_page INTEGER,
    auto_renewal_value INTEGER,
    auto_renewal_excerpt TEXT,
    auto_renewal_page INTEGER
);
"""

COLUMNS = [
    "doc_id", "source", "language",
    "provider_value", "provider_excerpt", "provider_page",
    "contract_type_value", "contract_type_excerpt", "contract_type_page",
    "monthly_cost_amount", "monthly_cost_currency", "monthly_cost_excerpt", "monthly_cost_page",
    "start_date_value", "start_date_excerpt", "start_date_page",
    "minimum_duration_months_value", "minimum_duration_months_excerpt", "minimum_duration_months_page",
    "notice_period_value", "notice_period_unit", "notice_period_excerpt", "notice_period_page",
    "auto_renewal_value", "auto_renewal_excerpt", "auto_renewal_page",
]

BASE = [
    ("05_rental_zurich_de", "data/documents/05_rental_zurich_de.pdf", "de",
     "Immobilien Limmat AG", "Vermieterin: Immobilien Limmat AG, Zürich", 1,
     "rental", "Mietvertrag für Wohnräume", 1,
     2100.0, "CHF", "Der monatliche Mietzins beträgt CHF 2'100.00 inkl. Nebenkosten.", 2,
     "2024-04-01", "Mietbeginn: 1. April 2024", 1,
     12, "Mindestmietdauer: 12 Monate", 2,
     3, "months", "Kündigungsfrist: 3 Monate auf Ende eines Monats", 3,
     1, "Der Vertrag verlängert sich stillschweigend.", 3),
    ("03_css_health_de", "data/documents/03_css_health_de.pdf", "de",
     "CSS Versicherung", "CSS Versicherung AG, Luzern", 1,
     "health_insurance", "Obligatorische Krankenpflegeversicherung (KVG)", 1,
     410.5, "CHF", "Monatsprämie: CHF 410.50", 1,
     "2026-01-01", "Versicherungsbeginn: 01.01.2026", 1,
     12, "Vertragsdauer: 12 Monate", 1,
     1, "months", "Kündigung bis 30. November auf Jahresende", 2,
     1, "Verlängert sich automatisch um ein Jahr.", 2),
    ("02_sunrise_mobile_fr", "data/documents/02_sunrise_mobile_fr.pdf", "fr",
     "Sunrise", "Sunrise GmbH, Opfikon", 1,
     "mobile", "Abonnement mobile Sunrise Up", 1,
     39.9, "CHF", "Prix mensuel de l'abonnement : CHF 39.90", 1,
     "2025-03-15", "Début du contrat : 15.03.2025", 1,
     12, "Durée minimale : 12 mois", 1,
     2, "months", "Délai de résiliation : 2 mois", 2,
     1, "Le contrat est renouvelé automatiquement.", 2),
    ("01_swisscom_internet_en", "data/documents/01_swisscom_internet_en.pdf", "en",
     "Swisscom", "Provider: Swisscom (Schweiz) AG", 1,
     "internet", "Home internet subscription (Fiber 1 Gbit/s)", 1,
     59.0, "CHF", "Monthly fee: CHF 59.00", 1,
     "2025-06-01", "Contract start: 1 June 2025", 1,
     24, "Minimum term: 24 months", 1,
     60, "days", "Notice period: 60 days", 2,
     0, "No automatic renewal after the minimum term.", 2),
]

LEASING = ("13_leasing_auto_de", "data/documents/13_leasing_auto_de.pdf", "de",
           "AutoLeasing Zug AG", "Leasinggeberin: AutoLeasing Zug AG", 1,
           "car_leasing", "Leasingvertrag Personenwagen", 1,
           480.0, "CHF", "Monatliche Leasingrate: CHF 480.00", 2,
           "2026-11-22", "Vertragsbeginn: 22.11.2026", 1,
           36, "Laufzeit: 36 Monate", 1,
           3, "months", "Kündigung mit 3 Monaten Frist", 3,
           0, "Keine automatische Verlängerung.", 3)

HOUSEHOLD_NULL = ("14_hausrat_mobiliar_de", "data/documents/14_hausrat_mobiliar_de.pdf", "de",
                  "Die Mobiliar", "Versicherer: Schweizerische Mobiliar", 1,
                  "household_insurance", "Hausratversicherung", 1,
                  None, None, None, None,
                  "2026-01-01", "Versicherungsbeginn: 01.01.2026", 1,
                  12, "Vertragsdauer: 1 Jahr", 1,
                  3, "months", "Kündigungsfrist: 3 Monate", 2,
                  1, "Verlängert sich jeweils um ein Jahr.", 2)


def write_db(path: Path, rows: list[tuple]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    conn = sqlite3.connect(path)
    conn.execute(SCHEMA)
    placeholders = ",".join("?" for _ in COLUMNS)
    conn.executemany(f"INSERT INTO contracts ({','.join(COLUMNS)}) VALUES ({placeholders})", rows)
    conn.commit()
    conn.close()


def main() -> None:
    write_db(ROOT / "data" / "swisslife_v1.sqlite", BASE)
    write_db(ROOT / "data" / "scenarios" / "low_reserve" / "swisslife_v1.sqlite", BASE + [LEASING])
    write_db(ROOT / "data" / "scenarios" / "missing_cost" / "swisslife_v1.sqlite", BASE + [HOUSEHOLD_NULL])
    print("v1 SQLite generated.")


if __name__ == "__main__":
    main()
