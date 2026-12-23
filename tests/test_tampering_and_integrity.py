"""Tests for audit hash-chain tamper detection, file integrity checks, and SQL injection safety."""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from config.settings import DB_PATH, SQL_DIR
from src.analysis import run_sql_file
from src.security import (
    append_audit_event,
    build_integrity_baseline,
    verify_audit_chain,
    verify_integrity_baseline,
    verify_raw_manifest_integrity,
)


def test_real_raw_manifest_and_baseline_integrity():
    ok_raw, err_raw, n_raw = verify_raw_manifest_integrity()
    assert ok_raw, f"Raw manifest integrity failed: {err_raw}"
    assert n_raw >= 2

    ok_base, err_base, n_base = verify_integrity_baseline()
    assert ok_base, f"Integrity baseline failed: {err_base}"
    assert n_base >= 5

    ok_aud, err_aud, _ = verify_audit_chain()
    assert ok_aud, f"Audit hash chain failed: {err_aud}"


def test_audit_log_tampering_is_detected(tmp_path: Path):
    audit_file = tmp_path / "audit.jsonl"
    append_audit_event("admin", "admin", "event_1", {"k": 1}, audit_path=audit_file)
    append_audit_event("analyst", "analyst", "event_2", {"k": 2}, audit_path=audit_file)
    append_audit_event("admin", "admin", "event_3", {"k": 3}, audit_path=audit_file)

    ok, errs, n = verify_audit_chain(audit_file)
    assert ok and n == 3 and not errs

    # Tamper with event 2 payload
    lines = audit_file.read_text(encoding="utf-8").splitlines()
    rec2 = json.loads(lines[1])
    rec2["action"] = "tampered_action"
    lines[1] = json.dumps(rec2)
    audit_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    ok2, errs2, _ = verify_audit_chain(audit_file)
    assert not ok2
    assert any("entry_hash mismatch" in e for e in errs2)


def test_file_integrity_tampering_is_detected(tmp_path: Path):
    target = tmp_path / "sample.txt"
    target.write_text("original content", encoding="utf-8")
    baseline = tmp_path / "baseline.json"
    build_integrity_baseline(baseline_path=baseline, files=[target])

    ok, errs, n = verify_integrity_baseline(baseline)
    assert ok and n == 1 and not errs

    target.write_text("tampered content", encoding="utf-8")
    ok2, errs2, _ = verify_integrity_baseline(baseline)
    assert not ok2
    assert any("MODIFIED" in e for e in errs2)


def test_parameterised_sql_blocks_injection():
    conn = sqlite3.connect(DB_PATH)
    try:
        df = run_sql_file(
            conn,
            "08_filtered_contracts.sql",
            params={
                "fiscal_year": None,
                "psc_category": "' OR '1'='1",
                "award_type": None,
                "review_only": 0,
                "min_value": None,
                "limit_rows": 50,
            },
        )
    finally:
        conn.close()
    assert df.empty, "SQL injection payload must be treated as literal string and return 0 rows"
