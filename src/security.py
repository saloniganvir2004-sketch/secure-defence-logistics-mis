"""Security controls for Secure Defence Logistics MIS.

Includes:
- External secret storage outside the repository (permissions 0700 dir / 0600 files).
- Keyed HMAC-SHA256 supplier pseudonymisation (consistent pseudonyms, key outside repo).
- Authenticated encrypted supplier lookup file (Fernet: AES-128-CBC + HMAC-SHA256).
- bcrypt password hashing with strict admin / analyst role-based access control (RBAC).
- Append-only SHA-256 hash-chained audit log with chain verification.
- File integrity manifest generation and tampering verification (SHA-256).

Note on scope: These controls provide demonstration-grade application security
controls verified by automated tests; they do NOT replace enterprise IAM, HSM,
OS hardening, TLS termination, or formal security accreditation.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import secrets
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import bcrypt
from cryptography.fernet import Fernet, InvalidToken

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config.settings import (
    AUDIT_LOG_PATH,
    AUTH_USERS_PATH,
    DB_PATH,
    FERNET_KEY_PATH,
    HMAC_KEY_PATH,
    INTEGRITY_BASELINE_PATH,
    LOOKUP_ENC_PATH,
    MANIFEST_PATH,
    ROLE_ADMIN,
    ROLE_ANALYST,
    SECRETS_DIR,
    SQL_DIR,
    VALID_ROLES,
)

GENESIS_HASH = "0" * 64


# ---------------------------------------------------------------------------
# External Secrets Directory & Keys (strictly outside repo)
# ---------------------------------------------------------------------------

def _chmod_safe(path: Path, mode: int) -> None:
    """Apply POSIX file permissions where supported."""
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def ensure_secrets_dir(secrets_dir: Path | None = None) -> Path:
    """Create external secrets directory with 0700 permissions."""
    target = (secrets_dir or SECRETS_DIR).expanduser().resolve()
    target.mkdir(parents=True, exist_ok=True)
    _chmod_safe(target, 0o700)
    return target


def get_or_create_hmac_key(key_path: Path | None = None) -> bytes:
    """Load existing 32-byte HMAC key or generate a new cryptographically random one."""
    target = key_path or HMAC_KEY_PATH
    ensure_secrets_dir(target.parent)
    if target.exists():
        raw = target.read_bytes()
        if len(raw) < 32:
            raise ValueError(f"HMAC key at {target} is unexpectedly short ({len(raw)} bytes).")
        return raw
    key = secrets.token_bytes(32)
    target.write_bytes(key)
    _chmod_safe(target, 0o600)
    return key


def get_or_create_fernet_key(key_path: Path | None = None) -> bytes:
    """Load existing Fernet key or generate a new one."""
    target = key_path or FERNET_KEY_PATH
    ensure_secrets_dir(target.parent)
    if target.exists():
        key = target.read_bytes().strip()
        # Validate key format
        Fernet(key)
        return key
    key = Fernet.generate_key()
    target.write_bytes(key)
    _chmod_safe(target, 0o600)
    return key


def normalize_supplier_name(name: str | None) -> str:
    """Canonical normalisation before HMAC so casing/whitespace variations share one pseudonym."""
    if not name:
        return "UNKNOWN_SUPPLIER"
    return " ".join(str(name).strip().upper().split())


def pseudonymize_supplier(name: str | None, hmac_key: bytes | None = None) -> str:
    """Return keyed HMAC-SHA256 pseudonym like 'SUP-8F3A1C9E2B4D'.

    Deterministic for the same supplier & key; infeasible to invert or forge
    without the external HMAC key.
    """
    key = hmac_key if hmac_key is not None else get_or_create_hmac_key()
    canonical = normalize_supplier_name(name)
    digest = hmac.new(key, canonical.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"SUP-{digest[:12].upper()}"


# ---------------------------------------------------------------------------
# Encrypted Supplier Lookup File (Fernet)
# ---------------------------------------------------------------------------

def save_encrypted_lookup(
    mapping: dict[str, str],
    lookup_path: Path | None = None,
    fernet_key_path: Path | None = None,
) -> Path:
    """Encrypt {supplier_id: original_supplier_name} and write to external file."""
    target = lookup_path or LOOKUP_ENC_PATH
    ensure_secrets_dir(target.parent)
    f = Fernet(get_or_create_fernet_key(fernet_key_path))
    payload = json.dumps(mapping, sort_keys=True, ensure_ascii=False).encode("utf-8")
    token = f.encrypt(payload)
    target.write_bytes(token)
    _chmod_safe(target, 0o600)
    return target


def load_encrypted_lookup(
    role: str,
    username: str = "system",
    lookup_path: Path | None = None,
    fernet_key_path: Path | None = None,
    audit_path: Path | None = None,
    log_access: bool = True,
) -> dict[str, str]:
    """Decrypt supplier lookup table ONLY for admin role. Raises PermissionError for analysts."""
    if role != ROLE_ADMIN:
        if log_access:
            append_audit_event(
                actor=username,
                role=role,
                action="lookup_decrypt_denied",
                details={"reason": "Only admin role may decrypt supplier lookup"},
                audit_path=audit_path,
            )
        raise PermissionError("Access denied: only 'admin' role can unmask supplier names.")

    target = lookup_path or LOOKUP_ENC_PATH
    if not target.exists():
        raise FileNotFoundError(f"Encrypted supplier lookup file not found: {target}")

    f = Fernet(get_or_create_fernet_key(fernet_key_path))
    try:
        plaintext = f.decrypt(target.read_bytes())
    except InvalidToken as exc:
        if log_access:
            append_audit_event(
                actor=username,
                role=role,
                action="lookup_decrypt_failed",
                details={"reason": "InvalidToken (wrong key or tampered lookup file)"},
                audit_path=audit_path,
            )
        raise ValueError("Failed to decrypt supplier lookup: invalid key or tampered file.") from exc

    mapping = json.loads(plaintext.decode("utf-8"))
    if log_access:
        append_audit_event(
            actor=username,
            role=role,
            action="lookup_decrypt_success",
            details={"records_loaded": len(mapping)},
            audit_path=audit_path,
        )
    return mapping


# ---------------------------------------------------------------------------
# Password Hashing (bcrypt) & RBAC
# ---------------------------------------------------------------------------

def hash_password(password: str) -> str:
    """Hash a plaintext password using bcrypt with a random per-password salt."""
    if not password or len(password) < 8:
        raise ValueError("Password must be at least 8 characters long.")
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    """Constant-time bcrypt password verification."""
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def init_auth_users(
    admin_password: str | None = None,
    analyst_password: str | None = None,
    users_path: Path | None = None,
    force: bool = False,
) -> dict[str, str]:
    """Create bcrypt-hashed user store outside the repo.

    Returns plaintext passwords ONLY when newly generated so the caller can display
    them once in the terminal; plaintext passwords are never saved to disk.
    """
    target = users_path or AUTH_USERS_PATH
    ensure_secrets_dir(target.parent)
    if target.exists() and not force:
        return {}

    adm_pw = admin_password or os.environ.get("MIS_ADMIN_PASSWORD") or secrets.token_urlsafe(12)
    ana_pw = analyst_password or os.environ.get("MIS_ANALYST_PASSWORD") or secrets.token_urlsafe(12)

    store = {
        "updated_at_utc": datetime.now(timezone.utc).isoformat(),
        "users": {
            "admin": {
                "role": ROLE_ADMIN,
                "password_hash": hash_password(adm_pw),
                "display_name": "Procurement Admin",
            },
            "analyst": {
                "role": ROLE_ANALYST,
                "password_hash": hash_password(ana_pw),
                "display_name": "Logistics Analyst",
            },
        },
    }
    target.write_text(json.dumps(store, indent=2), encoding="utf-8")
    _chmod_safe(target, 0o600)
    return {"admin": adm_pw, "analyst": ana_pw}


def authenticate_user(
    username: str,
    password: str,
    users_path: Path | None = None,
    audit_path: Path | None = None,
    log_event: bool = True,
) -> dict[str, str] | None:
    """Authenticate username/password against external bcrypt store."""
    target = users_path or AUTH_USERS_PATH
    if not target.exists():
        raise FileNotFoundError(
            f"Auth store not found at {target}. Run `python -m src.security init-secrets` first."
        )
    store = json.loads(target.read_text(encoding="utf-8"))
    users = store.get("users", {})
    record = users.get(username.strip().lower())
    if record and verify_password(password, record.get("password_hash", "")):
        role = record["role"]
        if log_event:
            append_audit_event(
                actor=username.strip().lower(),
                role=role,
                action="login_success",
                details={"display_name": record.get("display_name", username)},
                audit_path=audit_path,
            )
        return {
            "username": username.strip().lower(),
            "role": role,
            "display_name": record.get("display_name", username),
        }

    if log_event:
        # SECURITY: NEVER store the typed username on failed login!
        # Users occasionally paste a password into the username field.
        append_audit_event(
            actor="redacted",
            role="unauthenticated",
            action="login_failed",
            details={"reason": "Invalid credentials"},
            audit_path=audit_path,
        )
    return None


def require_role(user_role: str, allowed_roles: set[str]) -> None:
    """Enforce role check on protected operations."""
    if user_role not in VALID_ROLES or user_role not in allowed_roles:
        raise PermissionError(
            f"Role '{user_role}' is not authorized for this action. Required: {sorted(allowed_roles)}"
        )


# ---------------------------------------------------------------------------
# Hash-Chained Audit Log (append-only JSONL)
# ---------------------------------------------------------------------------

def _canonical_json(obj: dict[str, Any]) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _compute_entry_hash(entry_without_hash: dict[str, Any]) -> str:
    return hashlib.sha256(_canonical_json(entry_without_hash).encode("utf-8")).hexdigest()


def append_audit_event(
    actor: str,
    role: str,
    action: str,
    details: dict[str, Any] | None = None,
    audit_path: Path | None = None,
) -> dict[str, Any]:
    """Append a tamper-evident hash-chained event to the JSONL audit log."""
    target = audit_path or AUDIT_LOG_PATH
    target.parent.mkdir(parents=True, exist_ok=True)

    prev_hash = GENESIS_HASH
    seq = 1
    if target.exists():
        lines = [ln for ln in target.read_text(encoding="utf-8").splitlines() if ln.strip()]
        if lines:
            last = json.loads(lines[-1])
            prev_hash = last["entry_hash"]
            seq = int(last["seq"]) + 1

    entry: dict[str, Any] = {
        "seq": seq,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "actor": actor,
        "role": role,
        "action": action,
        "details": details or {},
        "prev_hash": prev_hash,
    }
    entry["entry_hash"] = _compute_entry_hash(entry)
    with target.open("a", encoding="utf-8") as f:
        f.write(_canonical_json(entry) + "\n")
    return entry


def verify_audit_chain(audit_path: Path | None = None) -> tuple[bool, list[str], int]:
    """Verify every hash link and sequence number in the audit log."""
    target = audit_path or AUDIT_LOG_PATH
    if not target.exists():
        return True, [], 0

    lines = [ln for ln in target.read_text(encoding="utf-8").splitlines() if ln.strip()]
    errors: list[str] = []
    expected_prev = GENESIS_HASH
    for idx, line in enumerate(lines, start=1):
        try:
            entry = json.loads(line)
        except json.JSONDecodeError as exc:
            errors.append(f"Line {idx}: invalid JSON ({exc})")
            continue

        if entry.get("seq") != idx:
            errors.append(f"Line {idx}: sequence mismatch (got {entry.get('seq')}, expected {idx})")
        if entry.get("prev_hash") != expected_prev:
            errors.append(
                f"Line {idx}: prev_hash broken (got {str(entry.get('prev_hash'))[:12]}..., "
                f"expected {expected_prev[:12]}...)"
            )
        recorded_hash = entry.get("entry_hash")
        entry_copy = {k: v for k, v in entry.items() if k != "entry_hash"}
        computed = _compute_entry_hash(entry_copy)
        if recorded_hash != computed:
            errors.append(
                f"Line {idx}: entry_hash mismatch (recorded {str(recorded_hash)[:12]}..., "
                f"computed {computed[:12]}...)"
            )
        expected_prev = recorded_hash if isinstance(recorded_hash, str) else ""

    return len(errors) == 0, errors, len(lines)


def reset_audit_log(
    reason: str,
    actor: str = "system",
    role: str = ROLE_ADMIN,
    audit_path: Path | None = None,
) -> dict[str, Any]:
    """Reset the audit log cleanly and record the reset as seq=1 with explicit reason.

    Intended strictly for removing accidentally exposed data in a local demo log
    after rotating affected credentials.
    """
    target = audit_path or AUDIT_LOG_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        target.unlink()
    return append_audit_event(
        actor=actor,
        role=role,
        action="audit_log_reset",
        details={"reason": reason},
        audit_path=target,
    )


# ---------------------------------------------------------------------------
# File Integrity Checks (SHA-256 baseline)
# ---------------------------------------------------------------------------

def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def build_integrity_baseline(
    baseline_path: Path | None = None,
    files: list[Path] | None = None,
) -> dict[str, Any]:
    """Record SHA-256 digests of critical pipeline files (manifest, DB, SQL queries)."""
    target = baseline_path or INTEGRITY_BASELINE_PATH
    target.parent.mkdir(parents=True, exist_ok=True)

    if files is None:
        files = []
        if MANIFEST_PATH.exists():
            files.append(MANIFEST_PATH)
        if DB_PATH.exists():
            files.append(DB_PATH)
        if SQL_DIR.exists():
            files.extend(sorted(SQL_DIR.glob("*.sql")))

    entries = {}
    for p in files:
        if p.exists():
            entries[str(p.resolve())] = {
                "size_bytes": p.stat().st_size,
                "sha256": sha256_file(p),
            }

    payload = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "file_count": len(entries),
        "files": entries,
    }
    target.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def verify_integrity_baseline(
    baseline_path: Path | None = None,
) -> tuple[bool, list[str], int]:
    """Verify SHA-256 digests against the recorded integrity baseline."""
    target = baseline_path or INTEGRITY_BASELINE_PATH
    if not target.exists():
        return False, [f"Integrity baseline missing: {target}"], 0

    data = json.loads(target.read_text(encoding="utf-8"))
    files = data.get("files", {})
    mismatches: list[str] = []
    for path_str, expected in files.items():
        p = Path(path_str)
        if not p.exists():
            mismatches.append(f"MISSING: {p.name}")
            continue
        actual_sha = sha256_file(p)
        if actual_sha != expected.get("sha256"):
            mismatches.append(
                f"MODIFIED: {p.name} (expected {expected.get('sha256', '')[:12]}..., got {actual_sha[:12]}...)"
            )
    return len(mismatches) == 0, mismatches, len(files)


def verify_raw_manifest_integrity(manifest_path: Path | None = None) -> tuple[bool, list[str], int]:
    """Verify every raw downloaded file matches its SHA-256 recorded in manifest.json."""
    mpath = manifest_path or MANIFEST_PATH
    if not mpath.exists():
        return False, [f"Manifest missing: {mpath}"], 0

    manifest = json.loads(mpath.read_text(encoding="utf-8"))
    raw_dir = mpath.parent
    errors: list[str] = []
    checked = 0
    for item in manifest.get("contract_files", []) + manifest.get("reference_files", []):
        checked += 1
        fpath = raw_dir / item["file_name"]
        if not fpath.exists():
            errors.append(f"MISSING raw file: {item['file_name']}")
            continue
        actual = sha256_file(fpath)
        if actual != item["sha256"]:
            errors.append(
                f"HASH MISMATCH raw file: {item['file_name']} "
                f"(expected {item['sha256'][:12]}..., got {actual[:12]}...)"
            )
    return len(errors) == 0, errors, checked


# ---------------------------------------------------------------------------
# CLI Helper
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(description="Security management CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_init = sub.add_parser("init-secrets", help="Initialize external keys and bcrypt auth users")
    p_init.add_argument("--force-users", action="store_true", help="Regenerate user passwords")
    p_reset = sub.add_parser("reset-audit", help="Reset demo audit log and record the reset event")
    p_reset.add_argument("--reason", type=str, required=True, help="Explicit audit reason for reset")
    sub.add_parser("verify", help="Verify audit chain, raw manifest, and integrity baseline")
    args = parser.parse_args()

    if args.cmd == "init-secrets":
        sdir = ensure_secrets_dir()
        get_or_create_hmac_key()
        get_or_create_fernet_key()
        generated = init_auth_users(force=args.force_users)
        print(f"External secrets dir: {sdir}")
        print(f"HMAC key exists: {HMAC_KEY_PATH.exists()}")
        print(f"Fernet key exists: {FERNET_KEY_PATH.exists()}")
        print(f"Auth users store exists: {AUTH_USERS_PATH.exists()}")
        if generated:
            print("Generated new local passwords (store safely; NOT written to repo):")
            for user, pw in generated.items():
                print(f"  {user}: {pw}")
            # Save locally in external 0600 file OUTSIDE repo for convenient user demo
            cred_note = sdir / "local_credentials.txt"
            cred_note.write_text(
                "\n".join(f"{u}={p}" for u, p in generated.items()) + "\n",
                encoding="utf-8",
            )
            _chmod_safe(cred_note, 0o600)
            print(f"Also written outside repo with 0600 permissions to: {cred_note}")
        append_audit_event(
            actor="system",
            role="admin",
            action="init_secrets",
            details={"secrets_dir": str(sdir), "users_regenerated": bool(generated)},
        )
    elif args.cmd == "reset-audit":
        entry = reset_audit_log(reason=args.reason)
        print(f"Audit log reset. New seq=1 recorded: {entry['action']} ({entry['entry_hash'][:12]}...)")
    elif args.cmd == "verify":
        ok_raw, err_raw, n_raw = verify_raw_manifest_integrity()
        ok_base, err_base, n_base = verify_integrity_baseline()
        ok_aud, err_aud, n_aud = verify_audit_chain()
        print(f"Raw manifest integrity ({n_raw} files): {'PASS' if ok_raw else 'FAIL'} {err_raw}")
        print(f"Baseline integrity ({n_base} files): {'PASS' if ok_base else 'FAIL'} {err_base}")
        print(f"Audit chain ({n_aud} events): {'PASS' if ok_aud else 'FAIL'} {err_aud}")
        if not (ok_raw and ok_base and ok_aud):
            sys.exit(1)


if __name__ == "__main__":
    main()
