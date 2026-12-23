# Raw Data Directory

Only official, publicly available raw source files are stored here (and `.csv`/`.xlsx` binaries are `.gitignore`d).

Sources:
1. **USAspending.gov Official Bulk Award Download API** (`POST https://api.usaspending.gov/api/v2/bulk_download/awards/`)
   - Agency: Department of the Army (subtier of Department of Defense)
   - Award type codes: `A` (BPA Call), `B` (Purchase Order), `C` (Delivery Order), `D` (Definitive Contract)
2. **GSA Acquisition.gov Product and Service Codes (PSC) Manual** (`https://www.acquisition.gov/sites/default/files/manual/PSC%20April%202025.xlsx`)

Every file's source URL, download timestamp (UTC), row count, and SHA-256 checksum are tracked in `manifest.json`.
No synthetic, sample, filled, or classified/Indian defence data is permitted in this directory.
