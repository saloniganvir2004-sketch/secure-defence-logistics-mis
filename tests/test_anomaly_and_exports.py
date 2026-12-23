"""Tests for anomaly 'needs review' semantics, exports, and raw-vs-clean 30-row audit."""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import openpyxl
import pandas as pd
from pptx import Presentation

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from config.settings import (
    ANOMALY_SUMMARY_PATH,
    DB_PATH,
    EXCEL_REPORT_PATH,
    PPTX_REPORT_PATH,
    RAW_SAMPLE_AUDIT_PATH,
    TABLEAU_CSV_PATH,
)


def test_review_flags_never_use_fraud_label_and_include_reasons():
    conn = sqlite3.connect(DB_PATH)
    try:
        statuses = {r[0] for r in conn.execute("SELECT DISTINCT review_status FROM review_flags").fetchall()}
        flagged_no_reason = conn.execute(
            "SELECT COUNT(*) FROM review_flags WHERE review_status = 'needs review' AND (review_reasons IS NULL OR TRIM(review_reasons) = '')"
        ).fetchone()[0]
    finally:
        conn.close()
    assert statuses.issubset({"normal", "needs review"})
    assert flagged_no_reason == 0
    summary = json.loads(ANOMALY_SUMMARY_PATH.read_text(encoding="utf-8"))
    assert "never be interpreted as fraud" in summary["disclaimer"].lower()


def test_generated_exports_exist_and_are_valid():
    assert EXCEL_REPORT_PATH.exists()
    wb = openpyxl.load_workbook(EXCEL_REPORT_PATH, read_only=True)
    assert len(wb.sheetnames) >= 7
    wb.close()

    assert PPTX_REPORT_PATH.exists()
    prs = Presentation(PPTX_REPORT_PATH)
    assert len(prs.slides) == 5

    assert TABLEAU_CSV_PATH.exists()
    df = pd.read_csv(TABLEAU_CSV_PATH)
    assert len(df) > 0
    assert "supplier_id" in df.columns


def test_30_random_records_raw_vs_clean_exact_match():
    assert RAW_SAMPLE_AUDIT_PATH.exists()
    df = pd.read_csv(RAW_SAMPLE_AUDIT_PATH)
    assert len(df) == 30
    assert (df["obligation_match"] == "EXACT").all()
