import re
import sqlite3
from pathlib import Path

import pytest

from sentinel import config

ROOT = Path(__file__).resolve().parents[1]


def test_no_wallclock_calls():
    """'Today' always comes from the injected Clock."""
    pattern = re.compile(r"datetime\.now\(|date\.today\(|datetime\.today\(|datetime\.utcnow\(")
    offenders = []
    for folder in ("sentinel", "mcp_servers", "evals"):
        for p in (ROOT / folder).rglob("*.py"):
            if pattern.search(p.read_text(encoding="utf-8")):
                offenders.append(str(p))
    assert offenders == []


def _create_table(text: str) -> str:
    m = re.search(r"CREATE TABLE IF NOT EXISTS contracts \((.*?)\);", text, re.S)
    return re.sub(r"\s+", " ", m.group(1)).strip()


def test_v1_schema_matches_reference():
    ref = (ROOT / "reference" / "extract.py").read_text()
    ours = (ROOT / "scripts" / "make_v1_db.py").read_text()
    assert _create_table(ref) == _create_table(ours)
    conn = sqlite3.connect(config.DATA_DIR / "swisslife_v1.sqlite")
    sql = conn.execute("SELECT sql FROM sqlite_master WHERE name='contracts'").fetchone()[0]
    assert re.sub(r"\s+", " ", sql.split("(", 1)[1].rsplit(")", 1)[0]).strip() == _create_table(ref)


def test_v1_db_is_read_only():
    from datetime import date

    from sentinel import data

    assert len(data.get_fixed_costs("base", date(2026, 11, 24))) == 4
    conn = sqlite3.connect(f"file:{data.v1_db_path('base')}?mode=ro", uri=True)
    with pytest.raises(sqlite3.OperationalError):
        conn.execute("DELETE FROM contracts")
