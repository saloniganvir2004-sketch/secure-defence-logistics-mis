"""Central path and configuration settings for Secure Defence Logistics MIS."""
from __future__ import annotations

import os
from pathlib import Path

# Repository root
REPO_ROOT = Path(__file__).resolve().parent.parent

# Data directories (inside repo, raw/processed artifacts are gitignored)
DATA_DIR = REPO_ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
PROCESSED_DIR = DATA_DIR / "processed"
MANIFEST_PATH = RAW_DIR / "manifest.json"

# SQLite database and logs
DB_PATH = PROCESSED_DIR / "defence_logistics.db"
REJECTED_LOG_PATH = PROCESSED_DIR / "rejected_rows.csv"
CHANGES_LOG_PATH = PROCESSED_DIR / "changes_log.csv"
RECONCILIATION_PATH = PROCESSED_DIR / "reconciliation.json"
ANOMALY_SUMMARY_PATH = PROCESSED_DIR / "anomaly_summary.json"
AUDIT_LOG_PATH = PROCESSED_DIR / "audit_log.jsonl"
INTEGRITY_BASELINE_PATH = PROCESSED_DIR / "integrity_baseline.json"

# SQL query directory
SQL_DIR = REPO_ROOT / "sql"

# Outputs directory
OUTPUTS_DIR = REPO_ROOT / "outputs"
EXCEL_REPORT_PATH = OUTPUTS_DIR / "Defence_Logistics_MIS_Report.xlsx"
PPTX_REPORT_PATH = OUTPUTS_DIR / "Defence_Logistics_Management_Deck.pptx"
TABLEAU_CSV_PATH = OUTPUTS_DIR / "army_contracts_tableau_ready.csv"
RAW_SAMPLE_AUDIT_PATH = PROCESSED_DIR / "raw_vs_clean_30_sample.csv"

# Secrets directory OUTSIDE the repository (never committed)
SECRETS_DIR = Path(
    os.environ.get(
        "MIS_SECRETS_DIR",
        str(Path.home() / ".config" / "secure_defence_logistics_mis"),
    )
).expanduser().resolve()

HMAC_KEY_PATH = SECRETS_DIR / "pseudonym_hmac.key"
FERNET_KEY_PATH = SECRETS_DIR / "lookup_fernet.key"
LOOKUP_ENC_PATH = SECRETS_DIR / "supplier_lookup.enc"
AUTH_USERS_PATH = SECRETS_DIR / "auth_users.json"

# Allowed roles
ROLE_ADMIN = "admin"
ROLE_ANALYST = "analyst"
VALID_ROLES = {ROLE_ADMIN, ROLE_ANALYST}

# Default analysis thresholds (transparent & documented)
NEARING_END_DAYS = 90
RULE_HIGH_VALUE_QUANTILE = 0.99
RULE_MOD_COUNT_THRESHOLD = 10
RULE_ZSCORE_THRESHOLD = 3.5
ISO_FOREST_CONTAMINATION = 0.02
ISO_FOREST_RANDOM_STATE = 42


def ensure_dirs() -> None:
    """Create local project directories (not secrets dir, handled by security module)."""
    for d in (RAW_DIR, PROCESSED_DIR, SQL_DIR, OUTPUTS_DIR):
        d.mkdir(parents=True, exist_ok=True)
