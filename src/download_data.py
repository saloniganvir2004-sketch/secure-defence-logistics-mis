"""Stage 1: Download real Department of the Army contract transactions from
USAspending.gov official bulk_download API and official PSC reference spreadsheet
from Acquisition.gov.

No synthetic, sample, filled, or guessed data is ever generated.
If any download fails, this script raises an error and stops immediately.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import sys
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

# Allow running directly as script
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config.settings import MANIFEST_PATH, RAW_DIR, ensure_dirs

USASPENDING_BULK_URL = "https://api.usaspending.gov/api/v2/bulk_download/awards/"
USASPENDING_STATUS_URL = "https://api.usaspending.gov/api/v2/download/status?file_name={file_name}"
USASPENDING_AWARD_COUNT_URL = "https://api.usaspending.gov/api/v2/search/spending_by_award_count/"
PSC_OFFICIAL_URL = "https://www.acquisition.gov/sites/default/files/manual/PSC%20April%202025.xlsx"
PSC_LOCAL_NAME = "psc_april_2025.xlsx"

# Complete representative months spanning the last 3 federal fiscal years
# (FY2024: Oct 2023-Sep 2024, FY2025: Oct 2024-Sep 2025, FY2026: Oct 2025-Sep 2026)
# March (mid-year baseline) and September (federal year-end obligation surge)
# give 6 complete comparable calendar months (~50k+ real transactions) across 3 FYs.
DEFAULT_COMPLETE_MONTHS = [
    {"label": "FY2024_2024-03", "fy": 2024, "start_date": "2024-03-01", "end_date": "2024-03-31"},
    {"label": "FY2024_2024-09", "fy": 2024, "start_date": "2024-09-01", "end_date": "2024-09-30"},
    {"label": "FY2025_2025-03", "fy": 2025, "start_date": "2025-03-01", "end_date": "2025-03-31"},
    {"label": "FY2025_2025-09", "fy": 2025, "start_date": "2025-09-01", "end_date": "2025-09-30"},
    {"label": "FY2026_2026-03", "fy": 2026, "start_date": "2026-03-01", "end_date": "2026-03-31"},
    {"label": "FY2026_2026-09", "fy": 2026, "start_date": "2026-09-01", "end_date": "2026-09-30"},
]

# Contract award types A/B/C/D (BPA Call, Purchase Order, Delivery Order, Definitive Contract)
# Note: IDVs are umbrella vehicles and excluded here to avoid double counting orders vs ceilings.
CONTRACT_AWARD_TYPES = ["A", "B", "C", "D"]


def sha256_file(path: Path) -> str:
    """Compute SHA-256 hex digest of a file."""
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def count_csv_rows(path: Path) -> int:
    """Count data rows (excluding header) in a CSV file."""
    # Allow large CSV fields common in government award descriptions
    csv.field_size_limit(min(sys.maxsize, 10_000_000))
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        try:
            next(reader)  # header
        except StopIteration:
            return 0
        return sum(1 for _ in reader)


def download_psc_reference(force: bool = False) -> dict[str, Any]:
    """Download official Product & Service Codes (PSC) Excel file from Acquisition.gov."""
    ensure_dirs()
    dest = RAW_DIR / PSC_LOCAL_NAME
    if dest.exists() and not force:
        print(f"[PSC] Using existing {dest.name} ({dest.stat().st_size:,} bytes)")
    else:
        print(f"[PSC] Downloading {PSC_OFFICIAL_URL} ...")
        resp = requests.get(
            PSC_OFFICIAL_URL,
            headers={"User-Agent": "Mozilla/5.0 (Secure-Defence-Logistics-MIS research script)"},
            timeout=60,
        )
        if resp.status_code != 200 or len(resp.content) < 10_000:
            raise RuntimeError(
                f"FAILED to download PSC reference: HTTP {resp.status_code}, size={len(resp.content)} bytes"
            )
        dest.write_bytes(resp.content)
        print(f"[PSC] Saved {dest.name} ({len(resp.content):,} bytes)")

    # Count rows in first sheet using openpyxl
    import openpyxl

    wb = openpyxl.load_workbook(dest, read_only=True, data_only=True)
    sheet_name = wb.sheetnames[0]
    ws = wb[sheet_name]
    row_count = sum(1 for _ in ws.iter_rows(min_row=2, values_only=True))
    wb.close()

    return {
        "file_name": dest.name,
        "source_name": "GSA Acquisition.gov Product and Service Codes (PSC) Manual",
        "source_url": PSC_OFFICIAL_URL,
        "downloaded_at_utc": datetime.now(timezone.utc).isoformat(),
        "size_bytes": dest.stat().st_size,
        "row_count": row_count,
        "sheet_name": sheet_name,
        "sha256": sha256_file(dest),
    }


def fetch_source_award_counts() -> dict[str, Any]:
    """Fetch official FY2024-FY2026 contract counts from USAspending API for context."""
    counts = {}
    for fy, start, end in [
        (2024, "2023-10-01", "2024-09-30"),
        (2025, "2024-10-01", "2025-09-30"),
        (2026, "2025-10-01", "2026-09-30"),
    ]:
        resp = requests.post(
            USASPENDING_AWARD_COUNT_URL,
            json={
                "filters": {
                    "agencies": [
                        {
                            "type": "awarding",
                            "tier": "subtier",
                            "name": "Department of the Army",
                            "toptier_name": "Department of Defense",
                        }
                    ],
                    "time_period": [{"start_date": start, "end_date": end}],
                    "award_type_codes": CONTRACT_AWARD_TYPES,
                }
            },
            timeout=30,
        )
        resp.raise_for_status()
        counts[f"FY{fy}"] = resp.json().get("results", {}).get("contracts")
    return counts


def request_usaspending_bulk_month(
    label: str,
    fy: int,
    start_date: str,
    end_date: str,
    force: bool = False,
    poll_timeout_s: int = 300,
) -> dict[str, Any]:
    """Request and download one complete month of Army prime contract transactions."""
    ensure_dirs()
    csv_dest = RAW_DIR / f"army_contracts_{label}.csv"
    meta_dest = RAW_DIR / f"army_contracts_{label}.meta.json"

    if csv_dest.exists() and meta_dest.exists() and not force:
        meta = json.loads(meta_dest.read_text(encoding="utf-8"))
        actual_sha = sha256_file(csv_dest)
        if actual_sha == meta.get("sha256"):
            print(f"[USAspending] Using verified existing {csv_dest.name} ({meta['row_count']:,} rows)")
            return meta

    payload = {
        "filters": {
            "prime_award_types": CONTRACT_AWARD_TYPES,
            "agencies": [
                {
                    "type": "awarding",
                    "tier": "subtier",
                    "name": "Department of the Army",
                    "toptier_name": "Department of Defense",
                }
            ],
            "date_type": "action_date",
            "date_range": {"start_date": start_date, "end_date": end_date},
        },
        "file_format": "csv",
    }

    print(f"[USAspending] Requesting bulk download for {label} ({start_date} to {end_date})...")
    resp = requests.post(USASPENDING_BULK_URL, json=payload, timeout=60)
    if resp.status_code != 200:
        raise RuntimeError(
            f"USAspending bulk_download request failed for {label}: HTTP {resp.status_code} {resp.text[:500]}"
        )
    req_data = resp.json()
    file_name = req_data.get("file_name")
    file_url = req_data.get("file_url")
    if not file_name or not file_url:
        raise RuntimeError(f"Unexpected USAspending response for {label}: {req_data}")

    # Poll status until finished (polite interval + retry on transient 403/429/5xx)
    status_url = USASPENDING_STATUS_URL.format(file_name=file_name)
    start_t = time.time()
    last_status = None
    consecutive_errors = 0
    while True:
        try:
            s_resp = requests.get(
                status_url,
                headers={"User-Agent": "SecureDefenceLogisticsMIS/1.0 (local research)"},
                timeout=30,
            )
            if s_resp.status_code in (403, 429, 500, 502, 503, 504):
                consecutive_errors += 1
                if consecutive_errors > 8:
                    s_resp.raise_for_status()
                wait_s = min(30, 5 * consecutive_errors)
                print(f"  [{label}] HTTP {s_resp.status_code}, backing off {wait_s}s...")
                time.sleep(wait_s)
                continue
            s_resp.raise_for_status()
            consecutive_errors = 0
        except requests.RequestException as exc:
            consecutive_errors += 1
            if consecutive_errors > 8:
                raise RuntimeError(f"Repeated polling error for {label}: {exc}") from exc
            time.sleep(min(30, 5 * consecutive_errors))
            continue

        s_data = s_resp.json()
        status = s_data.get("status")
        if status != last_status:
            print(f"  [{label}] status={status} elapsed={time.time() - start_t:.1f}s", flush=True)
            last_status = status
        elif int(time.time() - start_t) % 60 < 10:
            print(f"  [{label}] still {status} elapsed={time.time() - start_t:.1f}s", flush=True)
        if status == "finished":
            file_url = s_data.get("file_url", file_url)
            break
        if status == "failed":
            raise RuntimeError(f"USAspending download job failed for {label}: {s_data.get('message')}")
        if time.time() - start_t > poll_timeout_s:
            raise TimeoutError(f"USAspending download timed out for {label} after {poll_timeout_s}s")
        time.sleep(10)

    # Download ZIP
    print(f"  [{label}] Downloading ZIP from {file_url} ...")
    z_resp = requests.get(file_url, timeout=180, stream=True)
    if z_resp.status_code != 200:
        raise RuntimeError(f"Failed downloading ZIP for {label}: HTTP {z_resp.status_code}")

    zip_bytes = io.BytesIO()
    for chunk in z_resp.iter_content(chunk_size=1024 * 1024):
        zip_bytes.write(chunk)
    zip_bytes.seek(0)
    zip_size = len(zip_bytes.getvalue())
    print(f"  [{label}] Downloaded {zip_size / (1024*1024):.2f} MB zip")

    # Extract CSV (combine if USAspending splits into multiple part CSVs)
    extracted_parts = []
    with zipfile.ZipFile(zip_bytes) as zf:
        csv_members = [m for m in zf.namelist() if m.lower().endswith(".csv")]
        if not csv_members:
            raise RuntimeError(f"No CSV file inside USAspending ZIP for {label}: {zf.namelist()}")
        with csv_dest.open("wb") as out_f:
            for idx, member in enumerate(sorted(csv_members)):
                extracted_parts.append(member)
                with zf.open(member) as in_f:
                    if idx == 0:
                        out_f.write(in_f.read())
                    else:
                        # Skip header line for subsequent parts
                        in_f.readline()
                        out_f.write(in_f.read())

    row_count = count_csv_rows(csv_dest)
    digest = sha256_file(csv_dest)
    meta = {
        "file_name": csv_dest.name,
        "label": label,
        "fiscal_year": fy,
        "period_start": start_date,
        "period_end": end_date,
        "source_name": "USAspending.gov Official Bulk Award Download API (Department of the Army)",
        "source_url": USASPENDING_BULK_URL,
        "download_zip_url": file_url,
        "award_type_codes": CONTRACT_AWARD_TYPES,
        "zip_members": extracted_parts,
        "zip_size_bytes": zip_size,
        "size_bytes": csv_dest.stat().st_size,
        "row_count": row_count,
        "sha256": digest,
        "downloaded_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    meta_dest.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(f"  [{label}] Saved {csv_dest.name}: {row_count:,} rows, SHA-256={digest[:16]}...")
    return meta


def main() -> None:
    parser = argparse.ArgumentParser(description="Download real Army contract and PSC data.")
    parser.add_argument("--force", action="store_true", help="Re-download even if verified files exist.")
    parser.add_argument(
        "--months",
        type=str,
        default="",
        help="Optional comma-separated subset of labels (e.g. FY2024_2024-09,FY2025_2025-09).",
    )
    args = parser.parse_args()

    ensure_dirs()
    selected = DEFAULT_COMPLETE_MONTHS
    if args.months.strip():
        wanted = {m.strip() for m in args.months.split(",") if m.strip()}
        selected = [m for m in DEFAULT_COMPLETE_MONTHS if m["label"] in wanted]
        if not selected:
            raise ValueError(f"No matching month labels in {wanted}")

    print("=== Stage 1: Real Official Data Download ===")
    full_fy_counts = fetch_source_award_counts()
    print(f"Full FY Army contract award counts (for scope context): {full_fy_counts}")

    psc_meta = download_psc_reference(force=args.force)

    contract_metas = []
    for item in selected:
        meta = request_usaspending_bulk_month(
            label=item["label"],
            fy=item["fy"],
            start_date=item["start_date"],
            end_date=item["end_date"],
            force=args.force,
            poll_timeout_s=1800,
        )
        contract_metas.append(meta)
        time.sleep(2)

    # Always build manifest from ALL verified contract meta files on disk (never drops earlier verified months)
    all_metas: list[dict[str, Any]] = []
    for mp in sorted(RAW_DIR.glob("army_contracts_*.meta.json")):
        m = json.loads(mp.read_text(encoding="utf-8"))
        csv_p = RAW_DIR / m["file_name"]
        if csv_p.exists() and sha256_file(csv_p) == m.get("sha256"):
            all_metas.append(m)
    all_metas.sort(key=lambda m: m["period_start"])
    contract_metas = all_metas

    missing_planned = [
        {"label": item["label"], "fy": item["fy"], "start": item["start_date"], "end": item["end_date"]}
        for item in DEFAULT_COMPLETE_MONTHS
        if item["label"] not in {m["label"] for m in contract_metas}
    ]

    manifest = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "agency": "Department of the Army (subtier of Department of Defense)",
        "award_types_included": "Contracts only: A (BPA Call), B (Purchase Order), C (Delivery Order), D (Definitive Contract)",
        "scope_note": (
            "March and September, FY2024-FY2026 (sample months). "
            f"Currently verified: {len(contract_metas)} of 6 planned sample months. "
            "No 3-full-year or continuous-trend claims are made; no synthetic or filled data is used for missing months."
        ),
        "full_fy_award_counts_context": full_fy_counts,
        "periods_covered": [
            {"label": m["label"], "fy": m["fiscal_year"], "start": m["period_start"], "end": m["period_end"], "rows": m["row_count"]}
            for m in contract_metas
        ],
        "missing_planned_months": missing_planned,
        "total_raw_contract_rows": sum(m["row_count"] for m in contract_metas),
        "contract_files": contract_metas,
        "reference_files": [psc_meta],
    }
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"\n=== Download Complete ===")
    print(f"Total raw contract transaction rows: {manifest['total_raw_contract_rows']:,}")
    print(f"PSC reference rows: {psc_meta['row_count']:,}")
    print(f"Manifest written to: {MANIFEST_PATH}")


if __name__ == "__main__":
    main()
