"""One-command refresh orchestrator for Secure Defence Logistics MIS.

Runs every stage in strict order and stops immediately if any check fails:
  1. Verify secrets exist outside repo (initializes if missing).
  2. Download real data (optional --download flag; otherwise verifies existing manifest & SHA-256).
  3. Clean data -> SQLite -> reconciliation -> 30-row raw-vs-clean sample audit.
  4. Run Isolation Forest vs Rule Baseline anomaly screening.
  5. Generate Excel MIS report, 5-slide PPTX deck, and Tableau Public-ready CSV.
  6. Update file integrity baseline and verify raw manifest + integrity + audit chain.
  7. Run pytest automated test suite (unless --skip-tests).
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from config.settings import MANIFEST_PATH, ensure_dirs
from src.analysis import run_anomaly_detection
from src.exports import run_all_exports
from src.pipeline import run_pipeline
from src.security import (
    append_audit_event,
    build_integrity_baseline,
    ensure_secrets_dir,
    get_or_create_fernet_key,
    get_or_create_hmac_key,
    init_auth_users,
    verify_audit_chain,
    verify_integrity_baseline,
    verify_raw_manifest_integrity,
)


def main() -> None:
    parser = argparse.ArgumentParser(description="One-command refresh for Secure Defence Logistics MIS")
    parser.add_argument("--download", action="store_true", help="Run Stage 1 download before refreshing")
    parser.add_argument("--skip-tests", action="store_true", help="Skip pytest verification step")
    args = parser.parse_args()

    ensure_dirs()
    print("=== [1/6] Ensuring external secrets exist outside repo ===")
    sdir = ensure_secrets_dir()
    get_or_create_hmac_key()
    get_or_create_fernet_key()
    new_users = init_auth_users(force=False)
    if new_users:
        print(f"Created new auth users in {sdir}. Run `python -m src.security init-secrets --force-users` if needed.")
        cred_note = sdir / "local_credentials.txt"
        cred_note.write_text("\n".join(f"{u}={p}" for u, p in new_users.items()) + "\n", encoding="utf-8")
        try:
            import os
            os.chmod(cred_note, 0o600)
        except OSError:
            pass
        print(f"Demo login credentials written outside repo (0600): {cred_note}")

    if args.download:
        print("=== [2/6] Running Stage 1 data download ===")
        subprocess.run([sys.executable, str(ROOT / "src" / "download_data.py")], check=True)
    else:
        print("=== [2/6] Verifying existing raw manifest & SHA-256 hashes ===")
        if not MANIFEST_PATH.exists():
            raise RuntimeError("manifest.json missing. Re-run with --download first.")
        ok_raw, err_raw, n_raw = verify_raw_manifest_integrity()
        if not ok_raw:
            raise RuntimeError(f"Raw integrity check FAILED ({n_raw} files): {err_raw}")
        print(f"Raw manifest OK ({n_raw} files verified).")

    print("=== [3/6] Running Stage 2 cleaning pipeline -> SQLite + reconciliation ===")
    recon = run_pipeline(verify_raw_hashes=True)
    print(
        f"Loaded {recon['clean_transaction_rows']:,} transactions | "
        f"{recon['unique_contracts']:,} contracts | "
        f"{recon['rejected_rows']:,} rejected | "
        f"Reconciliation diff (after rejections): ${recon['diff_explained_by_rejections_usd']:.2f}"
    )

    print("=== [4/6] Running Stage 4 Isolation Forest vs Rule Baseline ===")
    anom = run_anomaly_detection()
    print(
        f"Scored {anom['total_contracts_scored']:,} contracts | "
        f"Needs review: {anom['comparison']['total_needs_review']:,} "
        f"(IF={anom['isolation_forest']['flagged_count']:,}, "
        f"Rules={anom['rule_baseline']['flagged_count']:,}, "
        f"Both={anom['comparison']['flagged_by_both']:,})"
    )

    print("=== [5/6] Generating Excel MIS, 5-slide PPTX, and Tableau CSV ===")
    exports = run_all_exports()
    print(json.dumps(exports, indent=2))

    print("=== [6/6] Updating & verifying integrity baseline and audit chain ===")
    build_integrity_baseline()
    append_audit_event(actor="system", role="admin", action="refresh_complete", details={"exports": list(exports.keys())})
    ok_b, err_b, n_b = verify_integrity_baseline()
    ok_a, err_a, n_a = verify_audit_chain()
    print(f"Integrity baseline ({n_b} files): {'PASS' if ok_b else 'FAIL'} {err_b}")
    print(f"Audit chain ({n_a} events): {'PASS' if ok_a else 'FAIL'} {err_a}")
    if not (ok_b and ok_a):
        sys.exit(1)

    if not args.skip_tests:
        print("=== Running pytest suite ===")
        subprocess.run([sys.executable, "-m", "pytest", "-v"], cwd=str(ROOT), check=True)

    print("\n=== ALL REFRESH STEPS PASSED ===")


if __name__ == "__main__":
    main()
