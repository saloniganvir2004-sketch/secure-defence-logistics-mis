# Verification Report — Secure Defence Logistics MIS

**Run timestamp:** 2026-12-23T09:21Z (14:51 IST)  
**Environment:** macOS arm64 · Python 3.12.15 (`.venv`) · Local SQLite · Zero paid tools  
**Coverage statement:** **March and September, FY2024–FY2026 (sample months)** — **6 of 6** complete sample months verified (**86,716 raw rows**). Not 3 full fiscal years; no continuous-trend claims.  
**Fresh-start command:** `python refresh.py`  
**Automated test suite:** **`27 passed in 7.01s`** (`pytest -v`)

---

## 1. Per-Month Raw Data Inventory & SHA-256 Checksums

| Sample Month | Period | Raw Rows | SHA-256 | Status |
|---|---|---:|---|---|
| `FY2024_2024-03` (Mar 2024) | `2024-03-01` to `2024-03-31` | **11,250** | `9067275f18f7bf9be6f3b60e63ef29c72e9eeabe57ba2eda34dc222874453298` | **PASS** |
| `FY2024_2024-09` (Sep 2024) | `2024-09-01` to `2024-09-30` | **21,458** | `eefb51db7d5488905e5c4e6b22f88ce439e38b4ab60c374e9987b9f1b29501fe` | **PASS** |
| `FY2025_2025-03` (Mar 2025) | `2025-03-01` to `2025-03-31` | **11,417** | `ba06e32844de13d8fd531161b85b038759088edf9c58bf7a88fd8379f03734c2` | **PASS** |
| `FY2025_2025-09` (Sep 2025) | `2025-09-01` to `2025-09-30` | **20,581** | `947cb77307d2b4f7e7f78db4a2db20ffc93878cf26a64a857523400ec7b472bf` | **PASS** |
| `FY2026_2026-03` (Mar 2026) | `2026-03-01` to `2026-03-31` | **11,238** | `64c0667499de5902a8052cb4fe0d1110eb933d080945673590fa2fb8de99eb0f` | **PASS** |
| `FY2026_2026-09` (Sep 2026) | `2026-09-01` to `2026-09-30` | **10,772** | `0b88a698da242d5f03ab44716f59c80b5a966f4e5300d455ad521d49ad40435c` | **PASS** |
| **Total Contract Rows** | **6 sample months** | **86,716** | All verified in `data/raw/manifest.json` | **PASS** |
| `psc_april_2025.xlsx` | Acquisition.gov PSC Apr 2025 | **6,108** (3,837 unique) | `5ae8159d8dff645f24e5b397decc4914f7efebb25f7777cbea8e75ab7e8430f4` | **PASS** |

---

## 2. PASS / FAIL Verification Table

| # | Check / Requirement | Status | Proof & Real Verified Counts |
|---|---|---|---|
| 1 | 6 sample months real USAspending Army data | **PASS** | All 6/6 months verified (`86,716` rows, 7/7 raw manifest hashes OK). |
| 2 | Official secondary reference source joined | **PASS** | Acquisition.gov PSC April 2025 (`3,837` unique codes). Match: **86,715 / 86,716 (`99.9988%`)**. 1 unmatched legacy row: `F401` (`2024-03-04`, `-$1,323.75`). |
| 3 | Exact source-to-DB reconciliation (`Decimal`) | **PASS** | Raw = **`$94,635,729,531.74`**, DB `transactions` = **`$94,635,729,531.74`**, DB `contracts` = **`$94,635,729,531.74`**. Diff = **`$0.00`**. Row count diff = **`0`**. |
| 4 | Modification hygiene & plain-English guide | **PASS** | Net period: **`$94.64B`**, deduped cumulative award value: **`$582.15B`**, naive sum (wrong): **`$3,098.26B`**, double-counting avoided: **`$2,516.11B`**. Raw-vs-DB naive diff = **`$0.00`** (`Decimal`). |
| 5 | Rejected & changed rows logged | **PASS** | `rejected_rows.csv`: **0** rejected. `changes_log.csv`: **5** whitespace normalisations logged (`[REDACTED_IN_LOG]` original supplier name). |
| 6 | Every sidebar filter drives every KPI/chart/table/export | **PASS** | Verified by `tests/test_filtered_analytics_sql.py` (6 tests comparing `get_filtered_analytics_bundle()` to direct SQLite across `psc_category`, `fiscal_year`, `award_type`, `review_only`, `min_value`, `horizon_days`, and empty state). |
| 7 | True match count + `"showing first 1,000"` | **PASS** | `sql/10_filtered_contracts_count.sql` returns exact count (**62,025** unfiltered; UI shows `"showing first 1,000"` whenever truncated). |
| 8 | Categorical month labels & `"as of"` end date | **PASS** | `Mar 2024`, `Sep 2024`, `Mar 2025`, `Sep 2025`, `Mar 2026`, `Sep 2026` tested via regex. End dates labeled **`as of 2026-09-28`** (**5,104** contracts ≤ 90 days). |
| 9 | Anomaly screening (`needs review`, never fraud) | **PASS** | Scored **62,025** contracts → **3,454** flagged `needs review` (IF=`1,241`, Rules=`2,886`, Both=`673`, Jaccard=`0.1948`). Zero fraud labels; every flag has plain-English reason text. |
| 10 | Failed logins redact username; passwords rotated; audit reset recorded | **PASS** | `src/security.py` sets `actor="redacted"` on failed login (tested). Both demo passwords rotated (`~/.config/secure_defence_logistics_mis/local_credentials.txt`, `0600`). Old exposed entry removed via `reset_audit_log`, recorded at `seq=1` (`audit_log_reset`). |
| 11 | German ministry rows match raw source | **PASS** | **253** total rows (**139** unique contracts, net **`-$10,422,672.90`**, including **69** rows / **48** contracts / **`-$6,543,782.50`** in Sep 2026) verified under UEI `M63QPLTNGLW7` (`BUNDESMINISTERIUM FÜR UMWELT, NATURSCHUTZ UND REAKTORSICHERHEIT`, office `0409 AQ HQ CONTRACT`). DB matches raw verbatim via test. |
| 12 | Streamlit Deploy button hidden | **PASS (config + CSS)** | `.streamlit/config.toml` sets `toolbarMode = "minimal"`; `app/dashboard.py` hides `[data-testid="stAppDeployButton"]`. *(Visual browser screenshot check not run.)* |
| 13 | Roles, pseudonyms, duplicates, tampering, SQLi | **PASS** | HMAC-SHA256 pseudonyms (key outside repo), Fernet lookup (Admin only), bcrypt auth, zero secrets in repo (`[]`), hash chain (`5 events PASS`), integrity baseline (`19 files PASS`), SQLi returns 0 rows. |
| 14 | Excel MIS, 5-slide PPTX, Tableau CSV, Docs | **PASS** | Excel (`140,854 bytes`, 8 sheets + charts), PPTX (`164,085 bytes`, 5 slides), Tableau CSV (`26,560,441 bytes`, pseudonymised). All docs updated to match verified counts. |
| 15 | 30 random records vs. raw source values | **PASS** | **30 / 30 `EXACT`** matches read directly from raw source CSVs (no 50k cap bug). |
| 16 | Automated pytest suite (fresh start) | **PASS** | **`27 passed in 7.01s`** (`refresh.py` exit code `0`). |

---

## 3. German Ministry Raw-Source Verification Breakdown

Entity: `BUNDESMINISTERIUM FÜR UMWELT, NATURSCHUTZ UND REAKTORSICHERHEIT` · UEI: `M63QPLTNGLW7` · Awarding Office: `0409 AQ HQ CONTRACT`

| Sample Month | Raw Rows | Contracts | Net Obligation (USD) |
|---|---:|---:|---:|
| `FY2024_2024-03` | 48 | 35 | `-$853,301.05` |
| `FY2024_2024-09` | 60 | 48 | `-$3,142,515.27` |
| `FY2025_2025-03` | 20 | 16 | `-$143,659.26` |
| `FY2025_2025-09` | 52 | 39 | `+$767,921.59` |
| `FY2026_2026-03` | 4 | 3 | `-$507,336.41` |
| `FY2026_2026-09` | 69 | 48 | `-$6,543,782.50` |
| **Total** | **253** | **139 unique** | **`-$10,422,672.90`** |

---

## 4. 30 Random Records: Raw Source vs. Cleaned DB

Source: `data/processed/raw_vs_clean_30_sample.csv` (`random_state=42`, read directly from source CSVs across all 6 sample months; supplier stays pseudonymised).

| # | Month | Award PIID | Mod (Raw → Clean) | Action Date (Raw → Clean) | Obligation USD (Raw → Clean) | Match | PSC (Raw → Joined) | Supplier Pseudonym |
|---:|---|---|---|---|---|---|---|---|
| 1 | `FY2024_2024-09` | `W912BV24F0317` | `0` → `0` | 2024-09-26 → 2024-09-26 | 65835.43 → 65835.43 | EXACT | `F999` → `F999` | `SUP-9D264229B021` |
| 2 | `FY2024_2024-09` | `W81K0019F0359` | `P00013` → `P00013` | 2024-09-10 → 2024-09-10 | 0.0 → 0.0 | EXACT | `Q518` → `Q518` | `SUP-B29F2B06A7AE` |
| 3 | `FY2025_2025-09` | `W31P4Q21F0052` | `P00183` → `P00183` | 2025-09-18 → 2025-09-18 | -1909.37 → -1909.37 | EXACT | `AC24` → `AC24` | `SUP-102CC085625B` |
| 4 | `FY2025_2025-03` | `W912EF25P0009` | `0` → `0` | 2025-03-07 → 2025-03-07 | 169667.33 → 169667.33 | EXACT | `B599` → `B599` | `SUP-1A02A01946A6` |
| 5 | `FY2026_2026-09` | `W31P4Q25C0023` | `P00007` → `P00007` | 2026-09-16 → 2026-09-16 | 13668227.48 → 13668227.48 | EXACT | `AC13` → `AC13` | `SUP-63D2C382B115` |
| 6 | `FY2025_2025-03` | `W58RGZ24F0415` | `P00002` → `P00002` | 2025-03-17 → 2025-03-17 | 0.0 → 0.0 | EXACT | `1615` → `1615` | `SUP-BCABB6262100` |
| 7 | `FY2026_2026-09` | `W31P4Q20F0386` | `P00019` → `P00019` | 2026-09-22 → 2026-09-22 | -11070.24 → -11070.24 | EXACT | `R425` → `R425` | `SUP-0F581F4FFF33` |
| 8 | `FY2025_2025-09` | `W50S7W25FA008` | `0` → `0` | 2025-09-19 → 2025-09-19 | 58350.0 → 58350.0 | EXACT | `1730` → `1730` | `SUP-908367759C96` |
| 9 | `FY2026_2026-09` | `W912CH26FA254` | `0` → `0` | 2026-09-17 → 2026-09-17 | 487229.07 → 487229.07 | EXACT | `2350` → `2350` | `SUP-32072CF6FA42` |
| 10 | `FY2024_2024-03` | `W911QX19F0075` | `P00043` → `P00043` | 2024-03-07 → 2024-03-07 | 1600000.0 → 1600000.0 | EXACT | `D325` → `D325` | `SUP-A6DA25A6B8DF` |
| 11 | `FY2024_2024-03` | `W91CRB24F0067` | `P00004` → `P00004` | 2024-03-07 → 2024-03-07 | -17.81 → -17.81 | EXACT | `DE01` → `DE01` | `SUP-FB97094C2485` |
| 12 | `FY2024_2024-03` | `W900KK23C0027` | `P00003` → `P00003` | 2024-03-04 → 2024-03-04 | 256553.73 → 256553.73 | EXACT | `AC13` → `AC13` | `SUP-A6A3C7EDA811` |
| 13 | `FY2025_2025-03` | `W912DY24C0048` | `P00001` → `P00001` | 2025-03-24 → 2025-03-24 | 0.0 → 0.0 | EXACT | `Y1JZ` → `Y1JZ` | `SUP-1EEE76CD036B` |
| 14 | `FY2026_2026-09` | `W912HN19F2042` | `P00007` → `P00007` | 2026-09-17 → 2026-09-17 | 0.0 → 0.0 | EXACT | `C219` → `C219` | `SUP-75EE69422B04` |
| 15 | `FY2025_2025-09` | `W912PP25P0009` | `0` → `0` | 2025-09-16 → 2025-09-16 | 249803.84 → 249803.84 | EXACT | `Z1AA` → `Z1AA` | `SUP-FD5BE798A1DF` |
| 16 | `FY2025_2025-09` | `W9127825FA204` | `0` → `0` | 2025-09-15 → 2025-09-15 | 153923.52 → 153923.52 | EXACT | `R499` → `R499` | `SUP-775C0016A822` |
| 17 | `FY2024_2024-03` | `0005` | `FA` → `FA` | 2024-03-05 → 2024-03-05 | 2028723.29 → 2028723.29 | EXACT | `R706` → `R706` | `SUP-7D211DA24BDE` |
| 18 | `FY2025_2025-09` | `W51AA125P0031` | `P00001` → `P00001` | 2025-09-11 → 2025-09-11 | 0.0 → 0.0 | EXACT | `5350` → `5350` | `SUP-7B67DD4C11EA` |
| 19 | `FY2024_2024-03` | `W9124D24F0152` | `0` → `0` | 2024-03-12 → 2024-03-12 | 163264.5 → 163264.5 | EXACT | `S203` → `S203` | `SUP-813DCB198F4C` |
| 20 | `FY2026_2026-09` | `W91QVN26FA341` | `P00005` → `P00005` | 2026-09-14 → 2026-09-14 | 50000.0 → 50000.0 | EXACT | `S114` → `S114` | `SUP-A5428DDE4561` |
| 21 | `FY2024_2024-09` | `W911SA24F2123` | `0` → `0` | 2024-09-24 → 2024-09-24 | 147719.59 → 147719.59 | EXACT | `C219` → `C219` | `SUP-9408994C76BB` |
| 22 | `FY2025_2025-09` | `W912P925FA102` | `P00001` → `P00001` | 2025-09-24 → 2025-09-24 | 236361.6 → 236361.6 | EXACT | `B503` → `B503` | `SUP-570A22AB2BC1` |
| 23 | `FY2026_2026-09` | `W912DW23P0051` | `P00005` → `P00005` | 2026-09-08 → 2026-09-08 | 463.15 → 463.15 | EXACT | `S205` → `S205` | `SUP-0A5F725E36A9` |
| 24 | `FY2025_2025-09` | `W911PT25PA021` | `0` → `0` | 2025-09-24 → 2025-09-24 | 80000.0 → 80000.0 | EXACT | `3455` → `3455` | `SUP-AE39707289A3` |
| 25 | `FY2025_2025-03` | `W519TC25P2197` | `0` → `0` | 2025-03-12 → 2025-03-12 | 57520.0 → 57520.0 | EXACT | `7F20` → `7F20` | `SUP-4D60CB242861` |
| 26 | `FY2025_2025-03` | `W911QX23C0005` | `P00018` → `P00018` | 2025-03-12 → 2025-03-12 | 393671.31 → 393671.31 | EXACT | `T016` → `T016` | `SUP-EB36B41DCC1E` |
| 27 | `FY2026_2026-09` | `W912LC25FA029` | `P00001` → `P00001` | 2026-09-08 → 2026-09-08 | 32130.0 → 32130.0 | EXACT | `R614` → `R614` | `SUP-CB0F134AEC23` |
| 28 | `FY2026_2026-03` | `W912EK26PA032` | `0` → `0` | 2026-03-31 → 2026-03-31 | 47688.85 → 47688.85 | EXACT | `5510` → `5510` | `SUP-DC8FD74531CB` |
| 29 | `FY2025_2025-03` | `W912DY22F0365` | `P00006` → `P00006` | 2025-03-13 → 2025-03-13 | 0.0 → 0.0 | EXACT | `N059` → `N059` | `SUP-E53844D5B223` |
| 30 | `FY2025_2025-03` | `W912DY25F0113` | `0` → `0` | 2025-03-06 → 2025-03-06 | 250000.0 → 250000.0 | EXACT | `Z1LB` → `Z1LB` | `SUP-7D933FEC53DA` |

---

## 5. Remaining Limitations (Stated Honestly)

1. **Sample months only (6 of 36 months):** Data covers **March and September, FY2024–FY2026 (sample months)** — not 3 full fiscal years or a continuous monthly series.
2. **One legacy unmatched PSC row:** `9700_8900_F401_U53_DEAC05990R22704_0` (`2024-03-04`, `-$1,323.75`) has no matching active/historical code in Acquisition.gov PSC April 2025 (`99.9988%` match rate).
3. **No ground-truth fraud labels:** Anomaly flags mean `needs review` only; precision/recall against real fraud cannot be measured.
4. **Local prototype security boundary:** File-based keys, Fernet lookup, bcrypt JSON auth, and local JSONL hash chaining are verified by unit tests — **not** enterprise IAM/SSO, HSM, TLS, SIEM remote audit shipping, or accredited for classified/production defence use.
5. **Interactive browser walkthrough not executed:** `app/dashboard.py` passed syntax checks, config/CSS Deploy-button checks, and backend SQL parity tests (`27/27`), but no automated headless browser clicked through live Streamlit widgets.
6. **Raw public CSVs contain recipient names locally:** Required for raw-vs-clean verification; `.gitignore`d and never stored inside SQLite, Excel, PPTX, or Tableau CSV.
