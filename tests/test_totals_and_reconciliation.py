"""Tests for reconciliation totals, source-to-DB accuracy, and row count accounting."""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from config.settings import DB_PATH, RECONCILIATION_PATH, SQL_DIR


def test_reconciliation_diff_is_zero():
    assert RECONCILIATION_PATH.exists(), "reconciliation.json missing"
    recon = json.loads(RECONCILIATION_PATH.read_text(encoding="utf-8"))
    assert recon["row_count_check_diff"] == 0, f"Row count mismatch: {recon['row_count_check_diff']}"
    assert abs(recon["diff_explained_by_rejections_usd"]) < 0.01, (
        f"Unexplained raw vs DB diff: {recon['diff_explained_by_rejections_usd']}"
    )
    assert abs(recon["diff_tx_vs_contracts_usd"]) < 0.01, (
        f"TX vs contracts roll-up diff: {recon['diff_tx_vs_contracts_usd']}"
    )


def test_sql_reconciliation_query_matches():
    assert DB_PATH.exists(), "SQLite DB missing"
    sql = (SQL_DIR / "07_reconciliation_totals.sql").read_text(encoding="utf-8")
    conn = sqlite3.connect(DB_PATH)
    try:
        row = conn.execute(sql).fetchone()
    finally:
        conn.close()
    tx_count, distinct_tx, contract_count, sup_count, psc_count, psc_matched, tx_sum, c_sum, diff = row
    assert tx_count > 0
    assert tx_count == distinct_tx
    assert contract_count > 0
    assert sup_count > 0
    assert psc_count > 1000
    assert psc_matched > 0
    assert abs(diff) < 0.01


def test_double_counting_raw_vs_db_exact():
    recon = json.loads(RECONCILIATION_PATH.read_text(encoding="utf-8"))
    dc = recon["double_counting_check"]
    assert abs(dc["raw_vs_db_naive_sum_diff_usd"]) < 0.01
    assert abs(
        dc["raw_naive_sum_total_dollars_obligated_usd"] - dc["naive_sum_total_dollars_obligated_usd"]
    ) < 0.01


def test_psc_join_coverage():
    recon = json.loads(RECONCILIATION_PATH.read_text(encoding="utf-8"))
    assert recon["psc_match_rate_pct"] > 90.0, (
        f"Expected >90% PSC match rate against official GSA file, got {recon['psc_match_rate_pct']}%"
    )
