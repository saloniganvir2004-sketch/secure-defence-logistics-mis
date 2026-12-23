"""Tests for RBAC, bcrypt password hashing, keyed HMAC pseudonyms, and encrypted lookup."""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from config.settings import DB_PATH, REPO_ROOT, ROLE_ADMIN, ROLE_ANALYST, SECRETS_DIR, TABLEAU_CSV_PATH
from src.security import (
    authenticate_user,
    get_or_create_fernet_key,
    init_auth_users,
    load_encrypted_lookup,
    pseudonymize_supplier,
    require_role,
    reset_audit_log,
    save_encrypted_lookup,
    verify_audit_chain,
)


def test_secrets_dir_is_outside_repo():
    assert SECRETS_DIR.resolve() != REPO_ROOT.resolve()
    assert REPO_ROOT.resolve() not in SECRETS_DIR.resolve().parents


def test_pseudonyms_are_keyed_deterministic_and_normalized():
    key1 = b"A" * 32
    key2 = b"B" * 32
    p1 = pseudonymize_supplier("  Example   Defence Corp ", hmac_key=key1)
    p2 = pseudonymize_supplier("example defence corp", hmac_key=key1)
    p3 = pseudonymize_supplier("EXAMPLE DEFENCE CORP", hmac_key=key2)
    assert p1 == p2
    assert p1 != p3
    assert p1.startswith("SUP-")
    assert "EXAMPLE" not in p1


def test_db_and_tableau_contain_only_pseudonyms():
    conn = sqlite3.connect(DB_PATH)
    try:
        tx_cols = [r[1].lower() for r in conn.execute("PRAGMA table_info(transactions)").fetchall()]
        c_cols = [r[1].lower() for r in conn.execute("PRAGMA table_info(contracts)").fetchall()]
        sample_ids = [r[0] for r in conn.execute("SELECT DISTINCT supplier_id FROM contracts LIMIT 50").fetchall()]
    finally:
        conn.close()
    assert "recipient_name" not in tx_cols
    assert "recipient_name" not in c_cols
    assert all(sid.startswith("SUP-") and len(sid) == 16 for sid in sample_ids)

    if TABLEAU_CSV_PATH.exists():
        header = TABLEAU_CSV_PATH.read_text(encoding="utf-8").splitlines()[0].lower()
        assert "recipient_name" not in header
        assert "supplier_id" in header


def test_rbac_and_encrypted_lookup_isolation(tmp_path: Path):
    users_file = tmp_path / "auth_users.json"
    fkey_file = tmp_path / "f.key"
    lookup_file = tmp_path / "lookup.enc"
    audit_file = tmp_path / "audit.jsonl"

    creds = init_auth_users(
        admin_password="StrongAdminPassword!1",
        analyst_password="StrongAnalystPassword!2",
        users_path=users_file,
        force=True,
    )
    # Plaintext passwords must NOT appear in auth store
    raw_store = users_file.read_text(encoding="utf-8")
    assert creds["admin"] not in raw_store
    assert creds["analyst"] not in raw_store

    adm = authenticate_user("admin", "StrongAdminPassword!1", users_path=users_file, audit_path=audit_file)
    ana = authenticate_user("analyst", "StrongAnalystPassword!2", users_path=users_file, audit_path=audit_file)
    bad = authenticate_user("admin", "WrongPassword123", users_path=users_file, audit_path=audit_file)
    assert adm and adm["role"] == ROLE_ADMIN
    assert ana and ana["role"] == ROLE_ANALYST
    assert bad is None

    # Role guard
    require_role(ROLE_ADMIN, {ROLE_ADMIN})
    with pytest.raises(PermissionError):
        require_role(ROLE_ANALYST, {ROLE_ADMIN})

    # Encrypted lookup file must not contain plaintext supplier name
    mapping = {"SUP-000000000001": "CONFIDENTIAL SUPPLIER ALPHA LLC"}
    save_encrypted_lookup(mapping, lookup_path=lookup_file, fernet_key_path=fkey_file)
    assert b"CONFIDENTIAL SUPPLIER ALPHA" not in lookup_file.read_bytes()

    # Analyst cannot decrypt
    with pytest.raises(PermissionError):
        load_encrypted_lookup(
            role=ROLE_ANALYST, username="analyst", lookup_path=lookup_file, fernet_key_path=fkey_file, audit_path=audit_file
        )
    # Admin can decrypt
    recovered = load_encrypted_lookup(
        role=ROLE_ADMIN, username="admin", lookup_path=lookup_file, fernet_key_path=fkey_file, audit_path=audit_file
    )
    assert recovered == mapping
    # Wrong key fails decryption
    wrong_key = tmp_path / "wrong.key"
    wrong_key.write_bytes(Fernet.generate_key())
    with pytest.raises(ValueError):
        load_encrypted_lookup(
            role=ROLE_ADMIN, username="admin", lookup_path=lookup_file, fernet_key_path=wrong_key, audit_path=audit_file
        )


def test_failed_login_never_logs_typed_username_and_reset_works(tmp_path: Path):
    users_file = tmp_path / "auth_users.json"
    audit_file = tmp_path / "audit.jsonl"
    init_auth_users(
        admin_password="AdminPassword!99",
        analyst_password="AnalystPassword!99",
        users_path=users_file,
        force=True,
    )
    accidental_secret = "SUPER_SECRET_PASTED_PW_123"
    res = authenticate_user(accidental_secret, "wrong", users_path=users_file, audit_path=audit_file)
    assert res is None

    log_text = audit_file.read_text(encoding="utf-8")
    assert accidental_secret not in log_text
    assert accidental_secret.lower() not in log_text.lower()
    assert '"actor":"redacted"' in log_text

    # Reset audit log removes old entries and records the reset at seq=1
    reset_entry = reset_audit_log(reason="test reset", audit_path=audit_file)
    assert reset_entry["seq"] == 1
    assert reset_entry["action"] == "audit_log_reset"
    ok, errs, count = verify_audit_chain(audit_file)
    assert ok and not errs and count == 1
    assert "login_failed" not in audit_file.read_text(encoding="utf-8")
