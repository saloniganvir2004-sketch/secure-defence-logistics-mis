"""Tests ensuring no duplicate transaction keys and no modification double-counting."""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from config.settings import DB_PATH, RECONCILIATION_PATH


def test_no_duplicate_transaction_keys_or_contract_keys():
    conn = sqlite3.connect(DB_PATH)
    try:
        tx_total, tx_uniq = conn.execute(
            "SELECT COUNT(*), COUNT(DISTINCT transaction_key) FROM transactions"
        ).fetchone()
        c_total, c_uniq = conn.execute(
            "SELECT COUNT(*), COUNT(DISTINCT contract_award_unique_key) FROM contracts"
        ).fetchone()
    finally:
        conn.close()
    assert tx_total == tx_uniq
    assert c_total == c_uniq


def test_contract_sum_matches_transaction_deltas_not_cumulative_snapshot():
    conn = sqlite3.connect(DB_PATH)
    try:
        # Pick contracts with >=2 transactions (modifications)
        multi = conn.execute(
            """
            SELECT contract_award_unique_key, total_obligated_value
            FROM contracts
            WHERE transaction_count >= 2
            LIMIT 25
            """
        ).fetchall()
        assert len(multi) > 0, "Expected at least some contracts with modifications"
        for award_key, c_total in multi:
            tx_sum = conn.execute(
                "SELECT SUM(federal_action_obligation) FROM transactions WHERE contract_award_unique_key = ?",
                (award_key,),
            ).fetchone()[0]
            assert abs(float(c_total) - float(tx_sum)) < 0.01
    finally:
        conn.close()


def test_double_counting_avoidance_metric_is_non_negative():
    recon = json.loads(RECONCILIATION_PATH.read_text(encoding="utf-8"))
    dc = recon["double_counting_check"]
    assert dc["avoided_double_count_usd"] >= 0.0
    assert dc["naive_sum_total_dollars_obligated_usd"] >= dc["deduped_latest_cumulative_obligated_usd"]
