# Project Status — Secure Defence Logistics MIS

Last updated: 2026-12-23T14:53+05:30
Project folder: `secure-defence-logistics-mis/`

## Done (Verified by Fresh `python refresh.py` & `27/27` pytest)
- **Stage 1 (Complete — 6/6 Sample Months):** Downloaded & SHA-256 verified **March and September, FY2024–FY2026 (sample months)** (**86,716 raw transactions**) + **GSA Acquisition.gov PSC April 2025** (`6,108` raw rows / `3,837` unique codes). Manifest: `data/raw/manifest.json` (`7/7` verified).
- **Stage 2 (Pipeline & Exact `Decimal` Reconciliation):** Fixed the 50k cap bug on the 30-row audit and IEEE-754 float64 accumulation drift on trillion-dollar naive sums. **86,716 raw = 86,716 clean + 0 rejected**; **5** whitespace normalisations logged; **`$0.00` diff** across raw CSV, DB `transactions`, DB `contracts`, and raw-vs-DB naive cumulative sum. **62,025** unique contracts, **15,959** pseudonymised suppliers, **`$2,516.11B`** double-counting avoided.
- **Stage 3 (Analytics & Global Filtering):** 17 separate parameterised `.sql` files in `sql/`. Every sidebar filter updates KPIs, charts, tables, supplier concentration, nearing-end-date (`as of 2026-09-28`), Needs Review queue, and CSV exports — verified against direct SQLite. True match count + `"showing first 1,000"` implemented. Categorical month labels (`Mar 2024`–`Sep 2026`).
- **Stage 4 (Anomaly Screening):** **3,454** flagged `needs review` (IF=`1,241`, Rules=`2,886`, Both=`673`, Jaccard=`0.1948`). Never labeled fraud; every flag shows plain-English reasons.
- **Stage 5 (Security & Audit Hardening):** Failed logins now log `actor: "redacted"` (never typed username). Both demo passwords rotated (`~/.config/secure_defence_logistics_mis/local_credentials.txt`, `0600`). Old exposed audit entry removed via `reset_audit_log`, recorded at `seq=1` (`audit_log_reset`). Live audit chain (`5 events`) and integrity baseline (`19 files`) PASS. Zero secret files inside repo.
- **Stage 6 (Dashboard):** `app/dashboard.py` updated with global filtering, plain-English modification guide, honest sample-month banner, hidden Deploy button (`.streamlit/config.toml` + CSS), empty/error states, and cached single-log Admin unmask toggle.
- **Stage 7 (Exports):** Regenerated `Defence_Logistics_MIS_Report.xlsx` (`140,854 bytes`), `Defence_Logistics_Management_Deck.pptx` (`164,085 bytes`, 5 slides), `army_contracts_tableau_ready.csv` (`26,560,441 bytes`, pseudonymised).
- **Stage 8 (Docs & Verification):** Updated `README.md`, `SYNOPSIS.md`, `DEMO_SCRIPT_60S.md`, `VERIFICATION_REPORT.md` (with per-month counts, German ministry raw-source breakdown, 30/30 `EXACT` audit table, and honest limitations). **`pytest -v`: `27 passed in 7.01s`.**

## Remaining Limitations
- Sample months only (**March & September, FY2024–FY2026**), not 3 full fiscal years or a continuous series.
- 1 legacy unmatched PSC row (`F401`, `2024-03-04`, `-$1,323.75`; `99.9988%` match rate).
- No ground-truth fraud labels; local prototype security boundary (see `VERIFICATION_REPORT.md`).
- Visual headless-browser click-through of Streamlit UI was not run in this automated pass.
