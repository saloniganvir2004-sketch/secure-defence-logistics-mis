# One-Page Executive Synopsis — Secure Defence Logistics MIS

**Purpose:** Zero-cost, auditable defence procurement Management Information System — an independent student prototype based on the public Army Design Bureau Data Analyst internship description; not affiliated with or endorsed by the Army. Demonstrates multi-source ingestion, SQL/Python cleaning, exact `Decimal` financial reconciliation, modification hygiene, anomaly screening, confidentiality controls, executive reporting, and automated verification.

## Data Sources & Period Covered
- **Primary Source:** USAspending.gov Official Bulk Award Download API — **Department of the Army** (DoD subtier), contract award types `A`, `B`, `C`, `D`.
- **Coverage:** **March and September, FY2024–FY2026 (sample months)** — **6 of 6** complete calendar months downloaded and SHA-256 verified (**86,716 raw contract transactions**):
  - `Mar 2024`: 11,250 · `Sep 2024`: 21,458 · `Mar 2025`: 11,417 · `Sep 2025`: 20,581 · `Mar 2026`: 11,238 · `Sep 2026`: 10,772.
  - *Not* 3 full fiscal years or a continuous monthly series; no continuous-trend claims are made.
- **Official Reference Source:** GSA Acquisition.gov **Product and Service Codes (PSC) Manual — April 2025** (`psc_april_2025.xlsx`) — **6,108 raw rows**, **3,837 unique codes**.
- **No synthetic, sample, filled, guessed, Indian, or classified defence data is used.**

## Verified Findings (Sample Months: Mar & Sep, FY2024–FY2026)
- **Exact Reconciliation (`Decimal` math):** **86,716 raw rows = 86,716 clean transactions + 0 rejected** (5 whitespace normalisations logged in `changes_log.csv`). **Net obligations this period:** **`$94,635,729,531.74`** (`$0.00` diff: raw CSV = DB `transactions` = DB `contracts`).
- **Plain-English Modification Hygiene:**
  - **Net obligations this period (`$94.64B`):** newly obligated minus deobligated dollars inside the 6 sample months (`SUM(federal_action_obligation)`).
  - **Cumulative award value (`$582.15B`):** each contract's lifetime obligated total so far, taken once per contract from its latest action (`total_dollars_obligated`).
  - **Why the naive sum (`$3,098.26B`) is wrong:** USAspending repeats lifetime totals on every modification row. Summing naively double-counts the same money, overstating these 62,025 contracts by **`$2,516.11B`** (`$0.00` raw-vs-DB diff verified).
- **Official PSC Join:** **99.9988%** match rate (**86,715 / 86,716**; 1 unmatched legacy row: `F401`, `2024-03-04`, `-$1,323.75`). Top categories: Facilities & Construction (**32.70%**, `$30.95B`), Weapons & Ammunition (**27.50%**, `$26.02B`), Professional Services (**7.20%**, `$6.81B`), Aircraft/Ships/Land Vehicles (**6.66%**, `$6.30B`), IT (**4.50%**, `$4.26B`).
- **Supplier Concentration:** **15,959 unique pseudonymised suppliers** (**13,315** positive-spend). **HHI = 235.68** (unconcentrated, <1,500), **CR5 = 24.60%**, **CR10 = 31.32%**, **CR20 = 39.21%**.
- **Lifecycle Monitoring (as of `2026-09-28`):** **5,104 contracts** have a period-of-performance end date within **90 days**.
- **Anomaly Screening (`needs review`, never fraud):** Out of **62,025** contracts scored, **3,454** are flagged `needs review` — **1,241** Isolation Forest (`contamination=0.02`), **2,886** 5-rule baseline (p99 ≥ `$20.57M`, ≥10 mods, >110% ceiling, |PSC z-score| ≥ 3.5, net < `-$100k`), and **673** both (**Jaccard = 0.1948**).
- **German Ministry Raw-Source Check:** All **253** rows (**139** unique contracts, net `-$10,422,672.90`, including **69** rows / **48** contracts / `-$6,543,782.50` in Sep 2026) match USAspending raw files verbatim under UEI `M63QPLTNGLW7` (`BUNDESMINISTERIUM FÜR UMWELT, NATURSCHUTZ UND REAKTORSICHERHEIT`, office `0409 AQ HQ CONTRACT`).

## Security, Integrity & Automated Deliverables
- **Security Controls:** External secrets dir (`~/.config/secure_defence_logistics_mis/`, `0700`/`0600`), keyed HMAC-SHA256 pseudonyms, Fernet-encrypted lookup (Admin only), rotated bcrypt passwords, failed logins redact typed username, parameterised SQL (17 `.sql` files), SHA-256 hash-chained audit log (reset recorded at `seq=1`), hidden Streamlit Deploy button.
- **Deliverables (`python refresh.py`):** SQLite DB, localhost Streamlit dashboard (`app/dashboard.py`, all sidebar filters applied to every KPI/chart/table/export with true match counts and `"showing first 1,000"`), Excel MIS (`141 KB`, 8 sheets + charts), 5-slide PPTX (`164 KB`), Tableau CSV (`26.6 MB`, pseudonymised), **27/27 pytest tests passing** (`7.01s`).
