"""Tests comparing get_filtered_analytics_bundle() against direct SQLite queries
for every KPI, Needs Review metric, supplier metric, nearing-end count, true count,
categorical month label, and empty states.
"""
from __future__ import annotations

import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from config.settings import DB_PATH
from src.analysis import get_filtered_analytics_bundle


def test_unfiltered_true_count_exceeds_limit_and_matches_sql():
    bundle = get_filtered_analytics_bundle(limit_rows=1000)
    conn = sqlite3.connect(DB_PATH)
    try:
        sql_count = conn.execute("SELECT COUNT(*) FROM contracts").fetchone()[0]
        sql_net = conn.execute("SELECT ROUND(SUM(total_obligated_value), 2) FROM contracts").fetchone()[0]
        sql_review = conn.execute("SELECT COUNT(*) FROM review_flags WHERE review_status = 'needs review'").fetchone()[0]
    finally:
        conn.close()

    assert bundle["true_match_count"] == sql_count
    assert len(bundle["filtered_contracts"]) == min(1000, sql_count)
    assert int(bundle["kpis"]["contract_count"]) == sql_count
    assert abs(float(bundle["kpis"]["net_obligations_this_period_usd"]) - float(sql_net)) < 0.01
    assert int(bundle["kpis"]["total_needs_review"]) == sql_review
    assert len(bundle["review_queue"]) == sql_review


def test_category_filter_matches_direct_sql_everywhere():
    conn = sqlite3.connect(DB_PATH)
    try:
        top_cat = conn.execute(
            "SELECT psc_category FROM contracts GROUP BY psc_category ORDER BY COUNT(*) DESC LIMIT 1"
        ).fetchone()[0]
        sql_cnt = conn.execute("SELECT COUNT(*) FROM contracts WHERE psc_category = ?", (top_cat,)).fetchone()[0]
        sql_net = conn.execute("SELECT ROUND(SUM(total_obligated_value), 2) FROM contracts WHERE psc_category = ?", (top_cat,)).fetchone()[0]
        sql_sup = conn.execute("SELECT COUNT(DISTINCT supplier_id) FROM contracts WHERE psc_category = ?", (top_cat,)).fetchone()[0]
        sql_rev = conn.execute(
            """
            SELECT COUNT(*) FROM contracts c
            JOIN review_flags r ON c.contract_award_unique_key = r.contract_award_unique_key
            WHERE c.psc_category = ? AND r.review_status = 'needs review'
            """,
            (top_cat,),
        ).fetchone()[0]
        sql_iso = conn.execute(
            """
            SELECT COUNT(*) FROM contracts c
            JOIN review_flags r ON c.contract_award_unique_key = r.contract_award_unique_key
            WHERE c.psc_category = ? AND r.iso_forest_flag = 1
            """,
            (top_cat,),
        ).fetchone()[0]
        sql_rule = conn.execute(
            """
            SELECT COUNT(*) FROM contracts c
            JOIN review_flags r ON c.contract_award_unique_key = r.contract_award_unique_key
            WHERE c.psc_category = ? AND r.rule_flag = 1
            """,
            (top_cat,),
        ).fetchone()[0]
        ref_date = conn.execute("SELECT MAX(latest_action_date) FROM contracts").fetchone()[0]
        sql_end = conn.execute(
            """
            SELECT COUNT(*) FROM contracts
            WHERE psc_category = ?
              AND pop_current_end_date IS NOT NULL AND pop_current_end_date != ''
              AND date(pop_current_end_date) >= date(?)
              AND date(pop_current_end_date) <= date(?, '+90 days')
            """,
            (top_cat, ref_date, ref_date),
        ).fetchone()[0]
    finally:
        conn.close()

    b = get_filtered_analytics_bundle(psc_category=top_cat, horizon_days=90, ref_date=ref_date, limit_rows=1000)
    assert b["true_match_count"] == sql_cnt
    assert int(b["kpis"]["contract_count"]) == sql_cnt
    assert abs(float(b["kpis"]["net_obligations_this_period_usd"]) - float(sql_net)) < 0.01
    assert int(b["kpis"]["unique_suppliers"]) == sql_sup
    assert int(b["kpis"]["total_needs_review"]) == sql_rev
    assert int(b["kpis"]["iso_forest_flagged"]) == sql_iso
    assert int(b["kpis"]["rule_flagged"]) == sql_rule
    assert len(b["review_queue"]) == sql_rev
    assert len(b["nearing_end"]) == sql_end
    assert set(b["category_mix"]["psc_category"]) == {top_cat}


def test_combined_review_only_and_min_value_filters():
    b = get_filtered_analytics_bundle(review_only=True, min_value=1_000_000.0)
    conn = sqlite3.connect(DB_PATH)
    try:
        sql_cnt = conn.execute(
            """
            SELECT COUNT(*) FROM contracts c
            JOIN review_flags r ON c.contract_award_unique_key = r.contract_award_unique_key
            WHERE r.review_status = 'needs review' AND c.total_obligated_value >= 1000000.0
            """
        ).fetchone()[0]
        sql_net = conn.execute(
            """
            SELECT ROUND(COALESCE(SUM(c.total_obligated_value), 0), 2) FROM contracts c
            JOIN review_flags r ON c.contract_award_unique_key = r.contract_award_unique_key
            WHERE r.review_status = 'needs review' AND c.total_obligated_value >= 1000000.0
            """
        ).fetchone()[0]
    finally:
        conn.close()
    assert b["true_match_count"] == sql_cnt
    assert abs(float(b["kpis"]["net_obligations_this_period_usd"]) - float(sql_net)) < 0.01
    assert len(b["review_queue"]) == sql_cnt


def test_empty_filter_state_returns_clean_zeros():
    b = get_filtered_analytics_bundle(psc_category="NONEXISTENT_CATEGORY_XYZ")
    assert b["true_match_count"] == 0
    assert int(b["kpis"]["contract_count"]) == 0
    assert float(b["kpis"]["net_obligations_this_period_usd"]) == 0.0
    assert b["filtered_contracts"].empty
    assert b["monthly_spend"].empty
    assert b["category_mix"].empty
    assert b["supplier_concentration_df"].empty
    assert b["supplier_concentration_metrics"]["hhi"] == 0.0
    assert b["nearing_end"].empty
    assert b["review_queue"].empty


def test_month_labels_are_categorical_text():
    b = get_filtered_analytics_bundle()
    assert not b["monthly_spend"].empty
    for lbl in b["monthly_spend"]["month_label"]:
        assert re.fullmatch(r"[A-Z][a-z]{2} \d{4}", lbl), f"Bad month label: {lbl!r}"


def test_fiscal_year_and_award_type_filters_match_direct_sql():
    conn = sqlite3.connect(DB_PATH)
    try:
        fy = conn.execute(
            "SELECT latest_fiscal_year FROM contracts GROUP BY latest_fiscal_year ORDER BY COUNT(*) DESC LIMIT 1"
        ).fetchone()[0]
        aw_type = conn.execute(
            "SELECT award_type FROM contracts WHERE award_type IS NOT NULL GROUP BY award_type ORDER BY COUNT(*) DESC LIMIT 1"
        ).fetchone()[0]
        sql_cnt, sql_net, sql_sup = conn.execute(
            "SELECT COUNT(*), ROUND(SUM(total_obligated_value), 2), COUNT(DISTINCT supplier_id) "
            "FROM contracts WHERE latest_fiscal_year = ? AND award_type = ?",
            (fy, aw_type),
        ).fetchone()
        sql_rev = conn.execute(
            """
            SELECT COUNT(*) FROM contracts c
            JOIN review_flags r ON c.contract_award_unique_key = r.contract_award_unique_key
            WHERE c.latest_fiscal_year = ? AND c.award_type = ? AND r.review_status = 'needs review'
            """,
            (fy, aw_type),
        ).fetchone()[0]
        sql_monthly_sum = conn.execute(
            """
            SELECT ROUND(SUM(t.federal_action_obligation), 2)
            FROM transactions t
            JOIN contracts c ON t.contract_award_unique_key = c.contract_award_unique_key
            WHERE c.latest_fiscal_year = ? AND c.award_type = ?
            """,
            (fy, aw_type),
        ).fetchone()[0]
    finally:
        conn.close()

    b = get_filtered_analytics_bundle(fiscal_year=fy, award_type=aw_type, limit_rows=1000)
    assert b["true_match_count"] == sql_cnt
    assert int(b["kpis"]["contract_count"]) == sql_cnt
    assert abs(float(b["kpis"]["net_obligations_this_period_usd"]) - float(sql_net)) < 0.01
    assert abs(float(b["monthly_spend"]["net_obligations_usd"].sum()) - float(sql_monthly_sum)) < 0.05
    assert int(b["kpis"]["unique_suppliers"]) == sql_sup
    assert int(b["kpis"]["total_needs_review"]) == sql_rev
    assert len(b["review_queue"]) == sql_rev
    # Verify supplier export DataFrame sum matches filtered net obligations
    assert abs(float(b["supplier_concentration_df"]["net_obligations_usd"].sum()) - float(sql_net)) < 0.05
    # Verify true count vs limit display contract
    if sql_cnt > 1000:
        assert len(b["filtered_contracts"]) == 1000
    else:
        assert len(b["filtered_contracts"]) == sql_cnt
