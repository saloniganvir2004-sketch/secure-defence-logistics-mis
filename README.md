# Secure Defence Logistics MIS

A free, open-source, auditable defence procurement Management Information System (MIS) — an independent student prototype based on the public Army Design Bureau Data Analyst internship description; not affiliated with or endorsed by the Army. It ingests **only real, public U.S. Department of the Army contract records** from USAspending.gov joined with the official **GSA Acquisition.gov Product and Service Codes (PSC)** reference taxonomy.

> **Coverage Statement:** **March and September, FY2024–FY2026 (sample months)** — 6 complete calendar months (**86,716 raw contract transactions**). This is **not** 3 full fiscal years or a continuous monthly time series; no continuous-trend claims are made.
>
> **Data Ethics & Safety Notice:** Zero synthetic, sample, filled, guessed, Indian, or classified defence data is used. Supplier names are treated as confidential for demonstration via keyed HMAC-SHA256 pseudonyms with keys stored strictly outside the repository.

---

## Quick Start (Clone → Download → Run)

Raw data, the SQLite database, generated exports, secrets, lookup files, and audit logs are intentionally excluded from this repository.

### 1. Create Environment & Install Dependencies
```bash
git clone https://github.com/saloniganvir2004-sketch/secure-defence-logistics-mis.git
cd secure-defence-logistics-mis

python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Download Official Public Data (USAspending.gov + Acquisition.gov)
```bash
# Downloads all 6 sample months (March & September, FY2024–FY2026)
# plus the official Acquisition.gov PSC April 2025 spreadsheet,
# verifies each file's row count & SHA-256, and writes data/raw/manifest.json.
python src/download_data.py
```

**Expected downloaded files & SHA-256 checksums** (source URLs: `https://api.usaspending.gov/api/v2/bulk_download/awards/` and `https://www.acquisition.gov/sites/default/files/manual/PSC%20April%202025.xlsx`):

| File (`data/raw/`) | Period | Rows | Size |
|---|---|---:|---:|
| `army_contracts_FY2024_2024-03.csv` | `2024-03-01` – `2024-03-31` | 11,250 | ~25 MB |
| `army_contracts_FY2024_2024-09.csv` | `2024-09-01` – `2024-09-30` | 21,458 | ~46 MB |
| `army_contracts_FY2025_2025-03.csv` | `2025-03-01` – `2025-03-31` | 11,417 | ~25 MB |
| `army_contracts_FY2025_2025-09.csv` | `2025-09-01` – `2025-09-30` | 20,581 | ~44 MB |
| `army_contracts_FY2026_2026-03.csv` | `2026-03-01` – `2026-03-31` | 11,238 | ~25 MB |
| `army_contracts_FY2026_2026-09.csv` | `2026-09-01` – `2026-09-30` | 10,772 | ~23 MB |
| `psc_april_2025.xlsx` | Official PSC Manual (Apr 2025) | 6,108 | ~452 KB |

**Download tips:**
- Downloads run **sequentially** with polite polling (`sleep(10)` + backoff) to avoid USAspending/Akamai rate limits (HTTP 403).
- Large September year-end jobs can sit in USAspending's server queue for several minutes; re-run `python src/download_data.py --months FY2025_2025-09` (or any comma-separated labels) to fetch only missing files without re-downloading verified ones.
- Existing verified files are checked by SHA-256 and automatically kept in `data/raw/manifest.json`.
- If a download fails or is blocked, the script stops immediately without generating synthetic data.

### 3. Build Everything in One Command
```bash
# Initializes external secrets outside the repo (~/.config/secure_defence_logistics_mis/),
# verifies raw SHA-256 hashes, cleans into SQLite, runs Isolation Forest vs. rule baseline,
# generates Excel MIS, 5-slide PPTX deck & Tableau CSV, verifies integrity & audit chain,
# and runs all 27 pytest checks.
python refresh.py
```

### 4. Launch Streamlit Dashboard on Localhost
```bash
streamlit run app/dashboard.py --server.address localhost
```
*(The Streamlit Deploy button is hidden via `.streamlit/config.toml` and CSS.)*

### Useful `make` Shortcuts
- `make download` — download missing sample months (preserves verified existing files)
- `make refresh` — run the full offline cleaning, analysis, export, integrity, and test pipeline
- `make verify` — check raw manifest SHA-256, DB/SQL integrity baseline, and audit hash chain
- `make test` — execute pytest automated tests (`27` tests)
- `make app` — start localhost Streamlit dashboard

### Local Login Credentials (Never Committed)
When `refresh.py` (or `python -m src.security init-secrets`) runs for the first time, random strong demo passwords are generated, **bcrypt-hashed**, and stored strictly **outside** this repository at:
- `~/.config/secure_defence_logistics_mis/auth_users.json` (`0600`)
- Local owner reference copy outside the repo: `~/.config/secure_defence_logistics_mis/local_credentials.txt` (`0600`)

Set `MIS_SECRETS_DIR` to override this location. To rotate passwords later:
```bash
python -m src.security init-secrets --force-users
```

Failed logins **never** record the typed username in `audit_log.jsonl` (recorded as `actor: "redacted"`).

---

## Project Structure

```
secure-defence-logistics-mis/
├── .streamlit/config.toml       # Hides Deploy button (toolbarMode="minimal")
├── config/settings.py           # Paths, external secrets dir, documented thresholds
├── data/
│   ├── raw/                     # 6 verified USAspending CSVs + PSC Excel + manifest.json (binaries gitignored)
│   └── processed/               # SQLite DB, rejected_rows.csv, changes_log.csv, reconciliation.json,
│                                # anomaly_summary.json, raw_vs_clean_30_sample.csv, audit_log.jsonl
├── sql/                         # 17 separate parameterised .sql files (schema + global + filtered queries)
├── src/
│   ├── download_data.py         # Real official API downloads + SHA-256 manifest
│   ├── pipeline.py              # Cleaning, Decimal reconciliation, modification hygiene, pseudonymisation
│   ├── analysis.py              # Filtered & global SQL bundle runner, HHI/CR5/CR10, Isolation Forest vs rules
│   ├── security.py              # External keys, HMAC pseudonyms, Fernet lookup, bcrypt, RBAC, hash chain, audit reset
│   └── exports.py               # Excel MIS (.xlsx), 5-slide deck (.pptx), Tableau CSV
├── app/dashboard.py             # Streamlit localhost dashboard (RBAC, global filters, true counts, empty/error states)
├── outputs/                     # Generated reports (gitignored)
├── tests/                       # 27 automated pytest tests
├── refresh.py                   # One-command orchestrator
├── SYNOPSIS.md                  # One-page executive summary
├── DEMO_SCRIPT_60S.md           # 60-second interview demo script
├── VERIFICATION_REPORT.md       # Final PASS/FAIL table, per-month counts, 30-row audit, limitations
└── STATUS.md                    # Honest stage-by-stage checkpoint log
```

---

## Key Verified Numbers (March & September, FY2024–FY2026 Sample Months)

| Metric | Value |
|---|---|
| Raw contract transaction rows | **86,716** (6/6 sample months SHA-256 verified) |
| Clean transactions / Rejected rows | **86,716** / **0** (row diff = `0`) |
| Unique contracts | **62,025** |
| Unique suppliers (pseudonymised) | **15,959** (**13,315** positive-spend) |
| Field normalisations logged | **5** (extra whitespace collapsed before HMAC; redacted in log) |
| PSC join match rate | **99.9988%** (**86,715 / 86,716**; 1 legacy row `F401` unmatched) |
| Net obligations this period | **`$94,635,729,531.74`** (`$0.00` diff raw vs DB vs contracts) |
| Cumulative award value (deduped latest snapshot) | **`$582,147,141,756.12`** |
| Naive sum (wrong, double-counted across mods) | **`$3,098,255,371,129.83`** (`$0.00` diff raw vs DB) |
| Double-counting avoided | **`$2,516,108,229,373.71`** |
| Supplier concentration | **HHI = 235.68** (unconcentrated), **CR5 = 24.60%**, **CR10 = 31.32%**, **CR20 = 39.21%** |
| Contracts ending ≤ 90 days (as of `2026-09-28`) | **5,104** |
| Flagged `needs review` (never fraud) | **3,454** (IF=`1,241`, Rules=`2,886`, Both=`673`, Jaccard=`0.1948`) |
| Automated tests | **27 / 27 passed** (`pytest -v`) |

---

## Limitations (Honest Scope)
- **Sample months only:** March and September, FY2024–FY2026 (6 complete months), not 3 full fiscal years or a continuous series.
- **No fraud labels:** Public USAspending data has no ground-truth fraud labels; anomaly flags mean `needs review` only.
- **Local prototype security:** Local key files, Fernet lookup, bcrypt JSON auth, and JSONL hash-chaining are tested locally; production defence systems require enterprise IAM/SSO, HSM/KMS, TLS, DB encryption at rest, remote append-only audit shipping, and formal accreditation.
- **Raw files on disk:** Downloaded USAspending source CSVs contain public recipient names required for raw-vs-clean verification; they are `.gitignore`d and never copied into SQLite, Excel, PPTX, or Tableau exports.
