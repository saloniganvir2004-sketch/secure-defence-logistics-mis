"""Tests for Streamlit Deploy button hiding and German ministry raw-source verification."""
from __future__ import annotations

import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from config.settings import RAW_DIR, REPO_ROOT


def test_streamlit_config_hides_deploy_button():
    cfg = REPO_ROOT / ".streamlit" / "config.toml"
    assert cfg.exists()
    text = cfg.read_text(encoding="utf-8")
    assert 'toolbarMode = "minimal"' in text
    dash_text = (REPO_ROOT / "app" / "dashboard.py").read_text(encoding="utf-8")
    assert "stAppDeployButton" in dash_text
    assert "showing first" in dash_text
    assert "as of {ref_date}" in dash_text
    assert "March and September, FY2024–FY2026 (sample months" in dash_text


def test_german_ministry_rows_match_raw_usaspending_source():
    csv.field_size_limit(10_000_000)
    sep_csv = RAW_DIR / "army_contracts_FY2026_2026-09.csv"
    assert sep_csv.exists()
    rows = []
    with sep_csv.open(encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            if "BUNDESMINISTERIUM" in (r.get("recipient_name") or "").upper():
                rows.append(r)
    assert len(rows) == 69
    assert {r.get("recipient_uei") for r in rows} == {"M63QPLTNGLW7"}
    assert len({r.get("contract_award_unique_key") for r in rows}) == 48
    net = sum(float(r.get("federal_action_obligation") or 0) for r in rows)
    assert abs(net - (-6_543_782.50)) < 0.01

    # Also verify SQLite DB pseudonymised count matches raw across ALL downloaded CSVs
    import sqlite3
    from config.settings import DB_PATH, MANIFEST_PATH
    import json
    from src.security import pseudonymize_supplier

    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    raw_all_rows = 0
    raw_all_contracts: set[str] = set()
    raw_all_net = 0.0
    sample_name = None
    for item in manifest["contract_files"]:
        with (RAW_DIR / item["file_name"]).open(encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                nm = r.get("recipient_name") or ""
                if "BUNDESMINISTERIUM" in nm.upper():
                    sample_name = nm
                    raw_all_rows += 1
                    raw_all_contracts.add(r.get("contract_award_unique_key") or "")
                    raw_all_net += float(r.get("federal_action_obligation") or 0)
    assert raw_all_rows > 0 and sample_name is not None
    sup_id = pseudonymize_supplier(sample_name)
    conn = sqlite3.connect(DB_PATH)
    try:
        db_rows, db_contracts, db_net = conn.execute(
            "SELECT COUNT(*), COUNT(DISTINCT contract_award_unique_key), ROUND(SUM(federal_action_obligation), 2) "
            "FROM transactions WHERE supplier_id = ?",
            (sup_id,),
        ).fetchone()
    finally:
        conn.close()
    assert db_rows == raw_all_rows
    assert db_contracts == len(raw_all_contracts)
    assert abs(float(db_net) - raw_all_net) < 0.01
