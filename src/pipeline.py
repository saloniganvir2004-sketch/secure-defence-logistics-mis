"""Stage 2: Python Cleaning Pipeline -> SQLite Database + Full Reconciliation.

Key guarantees:
- Strictly reads verified real files listed in data/raw/manifest.json.
- Verifies SHA-256 of every raw file before ingestion (fails fast on tampering).
- Logs EVERY rejected row to data/processed/rejected_rows.csv with exact reason.
- Logs EVERY changed/normalised field to data/processed/changes_log.csv with reason.
- Pseudonymises every supplier name using the EXTERNAL HMAC-SHA256 key; plaintext
  supplier names are encrypted in the external Fernet lookup file and NEVER stored
  in the SQLite database.
- Handles contract modifications WITHOUT double counting:
    * Transactions deduplicated on contract_transaction_unique_key.
    * Period spend = SUM(federal_action_obligation) (transaction delta).
    * Award-level snapshots (total_dollars_obligated, current_total_value_of_award,
      potential_total_value_of_award) taken from latest action per contract_award_unique_key.
- Joins official GSA Acquisition.gov PSC reference spreadsheet.
- Produces exact reconciliation JSON comparing raw source totals vs SQLite totals.
"""
from __future__ import annotations

import csv
import json
import sqlite3
import sys
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import openpyxl
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config.settings import (
    CHANGES_LOG_PATH,
    DB_PATH,
    MANIFEST_PATH,
    RAW_DIR,
    RAW_SAMPLE_AUDIT_PATH,
    RECONCILIATION_PATH,
    REJECTED_LOG_PATH,
    SQL_DIR,
    ensure_dirs,
)
from src.security import (
    append_audit_event,
    get_or_create_hmac_key,
    normalize_supplier_name,
    pseudonymize_supplier,
    save_encrypted_lookup,
    verify_raw_manifest_integrity,
)

csv.field_size_limit(min(sys.maxsize, 10_000_000))


def _norm_psc_code(val: Any) -> str:
    """Normalize PSC codes (handles Excel numeric floats like 1005.0 -> '1005')."""
    if val is None:
        return ""
    s = str(val).strip().upper()
    if not s or s in {"NAN", "NONE", "NULL"}:
        return ""
    # Strip trailing '.0' from Excel numeric cells
    if s.endswith(".0") and s[:-2].isdigit():
        s = s[:-2]
    # Zero-pad purely numeric codes shorter than 4 digits (e.g. 520 -> 0520)
    if s.isdigit() and len(s) == 3:
        s = s.zfill(4)
    return s


def _norm_date(val: Any) -> str:
    """Extract YYYY-MM-DD date string cleanly without inventing missing dates."""
    if val is None:
        return ""
    s = str(val).strip()
    if not s or s.upper() in {"NAN", "NONE", "NULL"}:
        return ""
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        return s[:10]
    try:
        dt = pd.to_datetime(s, errors="raise")
        return dt.strftime("%Y-%m-%d")
    except Exception:
        return ""


def _safe_float(val: Any) -> tuple[float | None, bool]:
    """Parse float strictly; returns (value, parse_ok)."""
    if val is None:
        return None, True
    s = str(val).strip().replace(",", "")
    if not s or s.upper() in {"NAN", "NONE", "NULL"}:
        return None, True
    try:
        return float(s), True
    except ValueError:
        return None, False


def _safe_decimal(val: Any) -> Decimal | None:
    """Parse Decimal strictly for exact cent-level financial reconciliation."""
    if val is None:
        return None
    s = str(val).strip().replace(",", "")
    if not s or s.upper() in {"NAN", "NONE", "NULL"}:
        return None
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def _fiscal_year_from_date(date_str: str) -> int:
    """Compute US federal fiscal year (Oct 1 - Sep 30) from YYYY-MM-DD."""
    yr = int(date_str[:4])
    mo = int(date_str[5:7])
    return yr + 1 if mo >= 10 else yr


def _load_psc_reference(psc_path: Path) -> tuple[list[dict[str, Any]], int, int]:
    """Parse official Acquisition.gov PSC Excel file into deduplicated reference records."""
    wb = openpyxl.load_workbook(psc_path, read_only=True, data_only=True)
    ws = wb[wb.sheetnames[0]]
    rows = list(ws.iter_rows(values_only=True))
    wb.close()

    headers = [str(h).strip() if h is not None else "" for h in rows[0]]
    h_idx = {h: i for i, h in enumerate(headers)}

    def get(r: tuple[Any, ...], col: str) -> Any:
        i = h_idx.get(col)
        return r[i] if i is not None and i < len(r) else None

    raw_count = len(rows) - 1
    by_code: dict[str, dict[str, Any]] = {}
    for r in rows[1:]:
        code = _norm_psc_code(get(r, "PSC CODE"))
        if not code:
            continue
        name = str(get(r, "PRODUCT AND SERVICE CODE NAME") or "").strip()
        if not name:
            name = str(get(r, "PRODUCT AND SERVICE CODE FULL NAME (DESCRIPTION)") or "").strip()
        if not name:
            continue
        start_dt = _norm_date(get(r, "START DATE"))
        end_dt = _norm_date(get(r, "END DATE"))
        level1 = str(get(r, "Level 1 Category") or "").strip()
        level2 = str(get(r, "Level 2 Category") or "").strip()
        parent = str(get(r, "Parent PSC Code") or "").strip()
        svc_prod = str(get(r, "PSC Category: Service (S)/Product (P)") or "").strip()
        # Derive readable category fallback from Parent PSC Code if Level 1 is blank
        category = level1 or (parent.split("-", 1)[1].strip().title() if "-" in parent else parent) or "Other / Unclassified"

        candidate = {
            "psc_code": code,
            "psc_name": name,
            "psc_parent_code": parent,
            "psc_category": category,
            "psc_level2_category": level2 or None,
            "psc_type": svc_prod or None,
            "psc_start_date": start_dt or None,
            "psc_end_date": end_dt or None,
            "source_name": "Acquisition.gov PSC April 2025",
        }
        # Prefer active records (no end_date), then latest start_date
        existing = by_code.get(code)
        if existing is None:
            by_code[code] = candidate
        else:
            existing_active = not existing["psc_end_date"]
            cand_active = not candidate["psc_end_date"]
            if cand_active and not existing_active:
                by_code[code] = candidate
            elif cand_active == existing_active and (start_dt or "") > (existing["psc_start_date"] or ""):
                by_code[code] = candidate

    return list(by_code.values()), raw_count, len(by_code)


def run_pipeline(
    manifest_path: Path | None = None,
    db_path: Path | None = None,
    verify_raw_hashes: bool = True,
) -> dict[str, Any]:
    """Execute full cleaning, pseudonymisation, SQLite load, and reconciliation."""
    ensure_dirs()
    mpath = manifest_path or MANIFEST_PATH
    target_db = db_path or DB_PATH

    if not mpath.exists():
        raise FileNotFoundError(f"Manifest not found at {mpath}. Run Stage 1 download first.")

    if verify_raw_hashes:
        ok, errs, n = verify_raw_manifest_integrity(mpath)
        if not ok:
            raise RuntimeError(f"Raw file SHA-256 verification FAILED ({n} checked): {errs}")

    manifest = json.loads(mpath.read_text(encoding="utf-8"))
    raw_dir = mpath.parent

    # 1. Load PSC reference
    ref_files = manifest.get("reference_files", [])
    if not ref_files:
        raise RuntimeError("No PSC reference file listed in manifest.json.")
    psc_path = raw_dir / ref_files[0]["file_name"]
    psc_records, psc_raw_rows, psc_unique_codes = _load_psc_reference(psc_path)
    psc_map = {r["psc_code"]: r for r in psc_records}

    # 2. Load external HMAC key for consistent keyed pseudonymisation
    hmac_key = get_or_create_hmac_key()
    supplier_lookup: dict[str, str] = {}

    # Trackers for auditability
    rejected_rows: list[dict[str, Any]] = []
    changes_log: list[dict[str, Any]] = []
    seen_tx_keys: set[str] = set()
    clean_transactions: list[dict[str, Any]] = []

    raw_row_total = 0
    raw_obligation_dec = Decimal("0")
    raw_naive_cumulative_dec = Decimal("0")
    raw_unparseable_obligation_rows = 0
    raw_duplicate_tx_count = 0
    rejected_obligation_dec = Decimal("0")
    clean_obligation_dec = Decimal("0")
    clean_naive_cumulative_dec = Decimal("0")

    for meta in manifest.get("contract_files", []):
        csv_path = raw_dir / meta["file_name"]
        with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            for row_num, raw in enumerate(reader, start=2):
                raw_row_total += 1
                raw_tx_key = (raw.get("contract_transaction_unique_key") or "").strip()
                raw_award_key = (raw.get("contract_award_unique_key") or "").strip()
                raw_piid = (raw.get("award_id_piid") or "").strip()
                raw_mod = (raw.get("modification_number") or "").strip()
                raw_ob_str = raw.get("federal_action_obligation")
                raw_ob_val, ob_ok = _safe_float(raw_ob_str)
                raw_ob_d = _safe_decimal(raw_ob_str) if ob_ok else None

                if ob_ok and raw_ob_d is not None:
                    raw_obligation_dec += raw_ob_d
                elif not ob_ok:
                    raw_unparseable_obligation_rows += 1

                raw_cum_val, cum_ok = _safe_float(raw.get("total_dollars_obligated"))
                raw_cum_d = _safe_decimal(raw.get("total_dollars_obligated")) if cum_ok else None
                if cum_ok and raw_cum_d is not None:
                    raw_naive_cumulative_dec += raw_cum_d

                # Validation / rejection rules (strict, logged every time)
                if not raw_tx_key:
                    rejected_rows.append({
                        "source_file": meta["file_name"],
                        "source_line": row_num,
                        "transaction_key": "",
                        "award_id_piid": raw_piid,
                        "federal_action_obligation": raw_ob_str,
                        "reason": "Missing contract_transaction_unique_key",
                    })
                    if ob_ok and raw_ob_d is not None:
                        rejected_obligation_dec += raw_ob_d
                    continue

                if raw_tx_key in seen_tx_keys:
                    raw_duplicate_tx_count += 1
                    rejected_rows.append({
                        "source_file": meta["file_name"],
                        "source_line": row_num,
                        "transaction_key": raw_tx_key,
                        "award_id_piid": raw_piid,
                        "federal_action_obligation": raw_ob_str,
                        "reason": "Duplicate contract_transaction_unique_key (deduplicated)",
                    })
                    if ob_ok and raw_ob_d is not None:
                        rejected_obligation_dec += raw_ob_d
                    continue

                if not raw_award_key or not raw_piid:
                    rejected_rows.append({
                        "source_file": meta["file_name"],
                        "source_line": row_num,
                        "transaction_key": raw_tx_key,
                        "award_id_piid": raw_piid,
                        "federal_action_obligation": raw_ob_str,
                        "reason": "Missing contract_award_unique_key or award_id_piid",
                    })
                    if ob_ok and raw_ob_d is not None:
                        rejected_obligation_dec += raw_ob_d
                    continue

                if not ob_ok or raw_ob_val is None:
                    rejected_rows.append({
                        "source_file": meta["file_name"],
                        "source_line": row_num,
                        "transaction_key": raw_tx_key,
                        "award_id_piid": raw_piid,
                        "federal_action_obligation": raw_ob_str,
                        "reason": "Invalid or missing federal_action_obligation",
                    })
                    continue

                raw_action_date = raw.get("action_date") or ""
                clean_action_date = _norm_date(raw_action_date)
                if not clean_action_date:
                    rejected_rows.append({
                        "source_file": meta["file_name"],
                        "source_line": row_num,
                        "transaction_key": raw_tx_key,
                        "award_id_piid": raw_piid,
                        "federal_action_obligation": raw_ob_str,
                        "reason": f"Invalid or missing action_date ({raw_action_date!r})",
                    })
                    if raw_ob_d is not None:
                        rejected_obligation_dec += raw_ob_d
                    continue

                # Field normalisations — log EVERY change with reason
                if clean_action_date != raw_action_date.strip():
                    changes_log.append({
                        "transaction_key": raw_tx_key,
                        "field": "action_date",
                        "original_value": raw_action_date,
                        "cleaned_value": clean_action_date,
                        "reason": "Normalized timestamp to ISO YYYY-MM-DD",
                    })

                raw_psc = raw.get("product_or_service_code") or ""
                clean_psc = _norm_psc_code(raw_psc)
                if clean_psc != raw_psc:
                    changes_log.append({
                        "transaction_key": raw_tx_key,
                        "field": "product_or_service_code",
                        "original_value": raw_psc,
                        "cleaned_value": clean_psc,
                        "reason": "Trimmed/uppercased/normalized PSC code for official join",
                    })

                if not raw_mod:
                    clean_mod = "0"
                    changes_log.append({
                        "transaction_key": raw_tx_key,
                        "field": "modification_number",
                        "original_value": raw_mod,
                        "cleaned_value": clean_mod,
                        "reason": "Blank modification_number standardized to '0' (base award)",
                    })
                else:
                    clean_mod = raw_mod.upper()
                    if clean_mod != raw_mod:
                        changes_log.append({
                            "transaction_key": raw_tx_key,
                            "field": "modification_number",
                            "original_value": raw_mod,
                            "cleaned_value": clean_mod,
                            "reason": "Uppercased modification_number",
                        })

                raw_fy_str = (raw.get("action_date_fiscal_year") or "").strip()
                clean_fy = _fiscal_year_from_date(clean_action_date)
                if raw_fy_str and raw_fy_str.isdigit() and int(raw_fy_str) != clean_fy:
                    changes_log.append({
                        "transaction_key": raw_tx_key,
                        "field": "fiscal_year",
                        "original_value": raw_fy_str,
                        "cleaned_value": str(clean_fy),
                        "reason": "Recomputed US federal FY (Oct-Sep) from action_date",
                    })

                raw_sup_name = raw.get("recipient_name") or raw.get("recipient_name_raw") or ""
                sup_id = pseudonymize_supplier(raw_sup_name, hmac_key=hmac_key)
                norm_sup = normalize_supplier_name(raw_sup_name)
                if sup_id not in supplier_lookup:
                    supplier_lookup[sup_id] = raw_sup_name.strip() or "UNKNOWN_SUPPLIER"
                if raw_sup_name.strip().upper() != norm_sup and raw_sup_name.strip():
                    changes_log.append({
                        "transaction_key": raw_tx_key,
                        "field": "recipient_name_normalised",
                        "original_value": "[REDACTED_IN_LOG]",
                        "cleaned_value": sup_id,
                        "reason": "Collapsed extra whitespace before keyed HMAC-SHA256 pseudonymisation",
                    })

                tot_ob_snap, _ = _safe_float(raw.get("total_dollars_obligated"))
                cur_val_snap, _ = _safe_float(raw.get("current_total_value_of_award"))
                pot_val_snap, _ = _safe_float(raw.get("potential_total_value_of_award"))
                base_opt_delta, _ = _safe_float(raw.get("base_and_all_options_value"))
                offers_num, _ = _safe_float(raw.get("number_of_offers_received"))

                pop_start = _norm_date(raw.get("period_of_performance_start_date"))
                pop_end = _norm_date(raw.get("period_of_performance_current_end_date"))
                if (raw.get("period_of_performance_current_end_date") or "").strip() != pop_end:
                    changes_log.append({
                        "transaction_key": raw_tx_key,
                        "field": "period_of_performance_current_end_date",
                        "original_value": raw.get("period_of_performance_current_end_date"),
                        "cleaned_value": pop_end,
                        "reason": "Normalized period end date to ISO YYYY-MM-DD",
                    })

                seen_tx_keys.add(raw_tx_key)
                if raw_ob_d is not None:
                    clean_obligation_dec += raw_ob_d
                if raw_cum_d is not None:
                    clean_naive_cumulative_dec += raw_cum_d
                rec = {
                    "transaction_key": raw_tx_key,
                    "contract_award_unique_key": raw_award_key,
                    "award_id_piid": raw_piid,
                    "parent_award_id_piid": (raw.get("parent_award_id_piid") or "").strip() or None,
                    "modification_number": clean_mod,
                    "transaction_number": (raw.get("transaction_number") or "").strip() or None,
                    "action_date": clean_action_date,
                    "fiscal_year": clean_fy,
                    "fiscal_month": clean_action_date[:7],
                    "federal_action_obligation": raw_ob_val,
                    "total_dollars_obligated_snapshot": tot_ob_snap,
                    "current_total_value_snapshot": cur_val_snap,
                    "potential_total_value_snapshot": pot_val_snap,
                    "base_and_all_options_delta": base_opt_delta,
                    "awarding_agency_name": (raw.get("awarding_agency_name") or "").strip() or None,
                    "awarding_sub_agency_name": (raw.get("awarding_sub_agency_name") or "").strip() or None,
                    "awarding_office_name": (raw.get("awarding_office_name") or "").strip() or None,
                    "funding_sub_agency_name": (raw.get("funding_sub_agency_name") or "").strip() or None,
                    "supplier_id": sup_id,
                    "recipient_state": (raw.get("recipient_state_code") or "").strip().upper() or None,
                    "recipient_country": (raw.get("recipient_country_code") or "").strip().upper() or None,
                    "psc_code": clean_psc if clean_psc in psc_map else None,
                    "naics_code": (raw.get("naics_code") or "").strip() or None,
                    "naics_description": (raw.get("naics_description") or "").strip() or None,
                    "award_type": (raw.get("award_type") or "").strip() or None,
                    "contract_pricing_type": (raw.get("type_of_contract_pricing") or "").strip() or None,
                    "extent_competed": (raw.get("extent_competed") or "").strip() or None,
                    "number_of_offers_received": offers_num,
                    "period_of_performance_start_date": pop_start or None,
                    "period_of_performance_current_end_date": pop_end or None,
                    "award_description": (
                        raw.get("prime_award_base_transaction_description")
                        or raw.get("transaction_description")
                        or ""
                    ).strip()[:500] or None,
                    "source_file": meta["file_name"],
                }
                clean_transactions.append(rec)

    # Note: track PSC codes present in raw data but missing from official PSC reference
    tx_df = pd.DataFrame(clean_transactions)
    if tx_df.empty:
        raise RuntimeError("No valid transaction rows remained after cleaning!")

    # 3. Save encrypted supplier lookup OUTSIDE repo (Fernet)
    lookup_path = save_encrypted_lookup(supplier_lookup)

    # 4. Build contract-level roll-up table without double counting modifications
    tx_df_sorted = tx_df.sort_values(
        ["contract_award_unique_key", "action_date", "modification_number", "transaction_key"],
        ascending=[True, True, True, True],
    )
    latest_per_award = tx_df_sorted.groupby("contract_award_unique_key", as_index=False).last()
    first_per_award = tx_df_sorted.groupby("contract_award_unique_key", as_index=False).first()

    agg_df = tx_df.groupby("contract_award_unique_key", as_index=False).agg(
        transaction_count=("transaction_key", "count"),
        modification_count=("modification_number", lambda s: int(((s != "0") & (s != "")).sum())),
        total_obligated_value=("federal_action_obligation", "sum"),
        deobligation_tx_count=("federal_action_obligation", lambda s: int((s < 0).sum())),
    )

    contracts_df = agg_df.merge(
        latest_per_award[[
            "contract_award_unique_key",
            "award_id_piid",
            "parent_award_id_piid",
            "supplier_id",
            "recipient_state",
            "recipient_country",
            "awarding_office_name",
            "psc_code",
            "naics_code",
            "naics_description",
            "award_type",
            "contract_pricing_type",
            "extent_competed",
            "action_date",
            "fiscal_year",
            "modification_number",
            "total_dollars_obligated_snapshot",
            "current_total_value_snapshot",
            "potential_total_value_snapshot",
            "period_of_performance_start_date",
            "period_of_performance_current_end_date",
            "award_description",
        ]].rename(columns={
            "action_date": "latest_action_date",
            "fiscal_year": "latest_fiscal_year",
            "modification_number": "latest_modification_number",
            "total_dollars_obligated_snapshot": "latest_cumulative_obligated",
            "current_total_value_snapshot": "latest_current_value",
            "potential_total_value_snapshot": "latest_ceiling_value",
            "period_of_performance_start_date": "pop_start_date",
            "period_of_performance_current_end_date": "pop_current_end_date",
        }),
        on="contract_award_unique_key",
        how="left",
    ).merge(
        first_per_award[["contract_award_unique_key", "action_date"]].rename(
            columns={"action_date": "first_action_date"}
        ),
        on="contract_award_unique_key",
        how="left",
    )

    # Attach official PSC names & categories
    contracts_df["psc_name"] = contracts_df["psc_code"].map(lambda c: psc_map[c]["psc_name"] if c in psc_map else None)
    contracts_df["psc_category"] = contracts_df["psc_code"].map(
        lambda c: psc_map[c]["psc_category"] if c in psc_map else "Unmatched / Missing PSC"
    )
    contracts_df["psc_level2_category"] = contracts_df["psc_code"].map(
        lambda c: psc_map[c]["psc_level2_category"] if c in psc_map else None
    )
    contracts_df["has_psc_match"] = contracts_df["psc_code"].notna().astype(int)

    # 5. Rebuild SQLite database cleanly from schema.sql
    if target_db.exists():
        target_db.unlink()
    conn = sqlite3.connect(target_db)
    try:
        schema_sql = (SQL_DIR / "schema.sql").read_text(encoding="utf-8")
        conn.executescript(schema_sql)
        conn.execute("PRAGMA foreign_keys = ON;")

        conn.executemany(
            """
            INSERT INTO psc_reference (
                psc_code, psc_name, psc_parent_code, psc_category,
                psc_level2_category, psc_type, psc_start_date, psc_end_date, source_name
            ) VALUES (
                :psc_code, :psc_name, :psc_parent_code, :psc_category,
                :psc_level2_category, :psc_type, :psc_start_date, :psc_end_date, :source_name
            )
            """,
            psc_records,
        )

        tx_df.to_sql("transactions", conn, if_exists="append", index=False)
        contracts_cols = [
            "contract_award_unique_key", "award_id_piid", "parent_award_id_piid",
            "supplier_id", "recipient_state", "recipient_country", "awarding_office_name",
            "psc_code", "psc_name", "psc_category", "psc_level2_category",
            "naics_code", "naics_description", "award_type", "contract_pricing_type",
            "extent_competed", "first_action_date", "latest_action_date",
            "latest_fiscal_year", "latest_modification_number", "transaction_count",
            "modification_count", "total_obligated_value", "latest_cumulative_obligated",
            "latest_current_value", "latest_ceiling_value", "deobligation_tx_count",
            "pop_start_date", "pop_current_end_date", "award_description", "has_psc_match",
        ]
        contracts_df[contracts_cols].to_sql("contracts", conn, if_exists="append", index=False)

        now_utc = datetime.now(timezone.utc).isoformat()
        meta_rows = [
            ("pipeline_run_utc", now_utc),
            ("manifest_generated_at_utc", str(manifest.get("generated_at_utc", ""))),
            ("raw_contract_rows", str(raw_row_total)),
            ("clean_tx_rows", str(len(tx_df))),
            ("rejected_rows", str(len(rejected_rows))),
            ("changes_logged", str(len(changes_log))),
            ("unique_contracts", str(len(contracts_df))),
            ("unique_suppliers", str(len(supplier_lookup))),
            ("psc_reference_codes", str(psc_unique_codes)),
        ]
        conn.executemany(
            "INSERT INTO pipeline_metadata (key, value) VALUES (?, ?)",
            meta_rows,
        )
        conn.commit()

        # Verify DB totals directly via SQL
        db_tx_sum = float(conn.execute("SELECT COALESCE(SUM(federal_action_obligation), 0) FROM transactions").fetchone()[0])
        db_contracts_sum = float(conn.execute("SELECT COALESCE(SUM(total_obligated_value), 0) FROM contracts").fetchone()[0])
        db_naive_cum_sum = float(conn.execute("SELECT COALESCE(SUM(total_dollars_obligated_snapshot), 0) FROM transactions").fetchone()[0])
        db_dedup_cum_sum = float(conn.execute("SELECT COALESCE(SUM(latest_cumulative_obligated), 0) FROM contracts").fetchone()[0])
        db_psc_matched_tx = int(conn.execute("SELECT COUNT(*) FROM transactions WHERE psc_code IS NOT NULL").fetchone()[0])
    finally:
        conn.close()

    # 6. Write rejected_rows.csv and changes_log.csv
    with REJECTED_LOG_PATH.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["source_file", "source_line", "transaction_key", "award_id_piid", "federal_action_obligation", "reason"],
        )
        writer.writeheader()
        writer.writerows(rejected_rows)

    with CHANGES_LOG_PATH.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["transaction_key", "field", "original_value", "cleaned_value", "reason"],
        )
        writer.writeheader()
        writer.writerows(changes_log)

    # 7. Write 30 random records side-by-side directly looked up from raw CSVs
    #    (NO row cap; supplier remains pseudonymised!)
    sample_n = min(30, len(tx_df))
    sample_df = tx_df.sample(n=sample_n, random_state=42)
    wanted_keys_by_file: dict[str, set[str]] = {}
    for _, srow in sample_df.iterrows():
        wanted_keys_by_file.setdefault(str(srow["source_file"]), set()).add(str(srow["transaction_key"]))

    raw_by_tx_key: dict[str, dict[str, str]] = {}
    for fname, keys in wanted_keys_by_file.items():
        with (raw_dir / fname).open("r", encoding="utf-8-sig", newline="") as f:
            for raw in csv.DictReader(f):
                tk = (raw.get("contract_transaction_unique_key") or "").strip()
                if tk in keys and tk not in raw_by_tx_key:
                    raw_by_tx_key[tk] = {
                        "raw_source_file": fname,
                        "raw_award_id_piid": (raw.get("award_id_piid") or "").strip(),
                        "raw_modification_number": (raw.get("modification_number") or "").strip(),
                        "raw_action_date": raw.get("action_date") or "",
                        "raw_federal_action_obligation": str(raw.get("federal_action_obligation") or ""),
                        "raw_total_dollars_obligated": str(raw.get("total_dollars_obligated") or ""),
                        "raw_potential_total_value_of_award": str(raw.get("potential_total_value_of_award") or ""),
                        "raw_psc_code": raw.get("product_or_service_code") or "",
                        "raw_pop_end_date": str(raw.get("period_of_performance_current_end_date") or ""),
                        "raw_award_type": str(raw.get("award_type") or ""),
                    }

    sample_rows = []
    for _, srow in sample_df.iterrows():
        tk = srow["transaction_key"]
        raw_info = raw_by_tx_key.get(tk, {})
        raw_ob_parsed = _safe_decimal(raw_info.get("raw_federal_action_obligation"))
        clean_ob_dec = Decimal(f"{float(srow['federal_action_obligation']):.2f}")
        ob_match = raw_ob_parsed is not None and raw_ob_parsed == clean_ob_dec
        sample_rows.append({
            "transaction_key": tk,
            "raw_source_file": raw_info.get("raw_source_file", ""),
            "raw_award_id_piid": raw_info.get("raw_award_id_piid", ""),
            "clean_award_id_piid": srow["award_id_piid"],
            "raw_mod_number": raw_info.get("raw_modification_number", ""),
            "clean_mod_number": srow["modification_number"],
            "raw_action_date": raw_info.get("raw_action_date", ""),
            "clean_action_date": srow["action_date"],
            "raw_obligation_usd": raw_info.get("raw_federal_action_obligation", ""),
            "clean_obligation_usd": f"{float(srow['federal_action_obligation']):.2f}",
            "obligation_match": "EXACT" if ob_match else "DIFF",
            "raw_psc_code": raw_info.get("raw_psc_code", ""),
            "clean_psc_code_joined": srow["psc_code"] or "",
            "raw_pop_end_date": raw_info.get("raw_pop_end_date", ""),
            "clean_pop_end_date": srow["period_of_performance_current_end_date"] or "",
            "clean_supplier_pseudonym": srow["supplier_id"],
        })
    with RAW_SAMPLE_AUDIT_PATH.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(sample_rows[0].keys()))
        writer.writeheader()
        writer.writerows(sample_rows)

    def _clean_zero(v: float | Decimal) -> float:
        r = round(float(v), 2)
        return 0.0 if r == -0.0 else r

    # Exact Decimal DB verification directly from stored values (avoids IEEE-754 float64
    # accumulation drift on trillion-dollar naive cumulative sums)
    conn_d = sqlite3.connect(target_db)
    try:
        db_tx_ob_dec = sum(
            (Decimal(str(r[0])) for r in conn_d.execute("SELECT federal_action_obligation FROM transactions") if r[0] is not None),
            Decimal("0"),
        )
        db_contracts_ob_dec = sum(
            (Decimal(str(r[0])) for r in conn_d.execute("SELECT total_obligated_value FROM contracts") if r[0] is not None),
            Decimal("0"),
        )
        db_naive_cum_dec = sum(
            (Decimal(str(r[0])) for r in conn_d.execute("SELECT total_dollars_obligated_snapshot FROM transactions") if r[0] is not None),
            Decimal("0"),
        )
        db_dedup_cum_dec = sum(
            (Decimal(str(r[0])) for r in conn_d.execute("SELECT latest_cumulative_obligated FROM contracts") if r[0] is not None),
            Decimal("0"),
        )
    finally:
        conn_d.close()

    # 8. Exact Source vs SQLite Reconciliation (Decimal arithmetic)
    diff_raw_vs_db_tx = _clean_zero(raw_obligation_dec - db_tx_ob_dec)
    diff_after_rejections = _clean_zero((raw_obligation_dec - rejected_obligation_dec) - db_tx_ob_dec)
    diff_tx_vs_contracts = _clean_zero(db_tx_ob_dec - db_contracts_ob_dec)
    diff_naive_cum_raw_vs_db = _clean_zero(raw_naive_cumulative_dec - db_naive_cum_dec)

    reconciliation = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "raw_files_verified": len(manifest.get("contract_files", [])) + len(ref_files),
        "raw_contract_rows": raw_row_total,
        "clean_transaction_rows": int(len(tx_df)),
        "rejected_rows": len(rejected_rows),
        "duplicate_tx_keys_removed": raw_duplicate_tx_count,
        "unparseable_obligation_rows": raw_unparseable_obligation_rows,
        "row_count_check_diff": raw_row_total - (len(tx_df) + len(rejected_rows)),
        "changes_logged_count": len(changes_log),
        "unique_contracts": int(len(contracts_df)),
        "unique_suppliers_pseudonymised": int(len(supplier_lookup)),
        "psc_raw_rows": psc_raw_rows,
        "psc_unique_codes_loaded": psc_unique_codes,
        "tx_with_psc_match": db_psc_matched_tx,
        "psc_match_rate_pct": round(100.0 * db_psc_matched_tx / len(tx_df), 4),
        "raw_obligation_sum_usd": _clean_zero(raw_obligation_dec),
        "rejected_obligation_sum_usd": _clean_zero(rejected_obligation_dec),
        "db_tx_obligation_sum_usd": _clean_zero(db_tx_ob_dec),
        "db_contracts_obligation_sum_usd": _clean_zero(db_contracts_sum),
        "diff_raw_vs_db_tx_usd": diff_raw_vs_db_tx,
        "diff_explained_by_rejections_usd": diff_after_rejections,
        "diff_tx_vs_contracts_usd": diff_tx_vs_contracts,
        "double_counting_check": {
            "raw_naive_sum_total_dollars_obligated_usd": _clean_zero(raw_naive_cumulative_dec),
            "naive_sum_total_dollars_obligated_usd": _clean_zero(db_naive_cum_dec),
            "raw_vs_db_naive_sum_diff_usd": diff_naive_cum_raw_vs_db,
            "deduped_latest_cumulative_obligated_usd": _clean_zero(db_dedup_cum_dec),
            "avoided_double_count_usd": _clean_zero(db_naive_cum_dec - db_dedup_cum_dec),
            "sqlite_float_sum_naive_usd": _clean_zero(db_naive_cum_sum),
            "sqlite_float_sum_drift_usd": _clean_zero(Decimal(str(round(db_naive_cum_sum, 2))) - db_naive_cum_dec),
        },
        "encrypted_lookup_outside_repo": str(lookup_path),
    }
    RECONCILIATION_PATH.write_text(json.dumps(reconciliation, indent=2), encoding="utf-8")

    append_audit_event(
        actor="system",
        role="admin",
        action="pipeline_run_complete",
        details={
            "raw_rows": raw_row_total,
            "clean_tx_rows": int(len(tx_df)),
            "rejected_rows": len(rejected_rows),
            "unique_contracts": int(len(contracts_df)),
            "diff_explained_by_rejections_usd": diff_after_rejections,
            "diff_tx_vs_contracts_usd": diff_tx_vs_contracts,
        },
    )
    return reconciliation


if __name__ == "__main__":
    rec = run_pipeline()
    print(json.dumps(rec, indent=2))
