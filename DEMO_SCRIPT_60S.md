# 60-Second Demo Script — Secure Defence Logistics MIS

**Target Audience:** Data Analyst Interview Panel / Procurement Leadership *(independent student prototype based on the public Army Design Bureau Data Analyst internship description; not affiliated with or endorsed by the Army)*  
**Total Time:** ~60 seconds  
**Prerequisites:** Run `python refresh.py` once beforehand, launch `make app`, and use rotated credentials from `~/.config/secure_defence_logistics_mis/local_credentials.txt`.

---

**[0:00 – 0:10] Real Data & Honest Coverage**  
> "This is the **Secure Defence Logistics MIS** — built solely with free tools on **86,716 real Department of the Army contract transactions** from USAspending.gov covering **March and September, FY2024–FY2026 (sample months)**, joined with the official **Acquisition.gov PSC April 2025** taxonomy (99.9988% match rate). Every raw file is SHA-256 verified. We make no 3-full-year or continuous-trend claims."

**[0:10 – 0:22] Analyst Login, Pseudonyms & Safe Audit Logging**  
- Sign in as **`analyst`** (rotated bcrypt password outside the repo). Note the Streamlit Deploy button is hidden.  
> "Suppliers are masked with **keyed HMAC-SHA256 pseudonyms** (`SUP-...`) whose key lives strictly outside the repo. Failed logins never log the typed username."

**[0:22 – 0:34] Modification Hygiene & Exact Global Filtering**  
- Toggle a PSC Category filter → point to KPIs, **Sample Month Spend**, **Filtered Contracts** (`X match — showing first 1,000`), and the plain-English guide.  
> "Every sidebar filter drives every KPI, chart, table, supplier metric, and review queue via parameterised SQL — verified against direct SQL tests. And summing cumulative award totals across modifications would overstate spend by **`$2.52 trillion`**; we separate net period obligations (**`$94.64B`**) from deduplicated cumulative value (**`$582.15B`**) with **`$0.00`** reconciliation diff."

**[0:34 – 0:46] Anomaly Screening ("Needs Review", Never Fraud)**  
- Open **Needs Review Queue** and **Nearing End Date** (`as of 2026-09-28`).  
> "Isolation Forest runs beside a 5-rule baseline (**3,454** flagged `needs review` across **62,025** contracts — never fraud — each with plain-English reasons)."

**[0:46 – 1:00] Admin RBAC, Audit Chain & One-Command Refresh**  
- Sign out → sign in as **`admin`** → toggle **Unmask Supplier Names** → open **Security & Audit (GLOBAL)**.  
> "Only **admin** can decrypt the external **Fernet** lookup file in memory, logged once per unlock into a SHA-256 hash-chained audit log. One command (`python refresh.py`) refreshes SQLite, Excel MIS, 5-slide PPTX, Tableau CSV, integrity checks, and all **27/27 pytest tests**."
