-- Schema for Secure Defence Logistics MIS (SQLite)
-- NOTE: Plaintext supplier names are NEVER stored in this database.
-- Only keyed HMAC-SHA256 pseudonyms (supplier_id) are stored here.

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS psc_reference (
    psc_code TEXT PRIMARY KEY,
    psc_name TEXT NOT NULL,
    psc_parent_code TEXT,
    psc_category TEXT,
    psc_level2_category TEXT,
    psc_type TEXT,
    psc_start_date TEXT,
    psc_end_date TEXT,
    source_name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS transactions (
    transaction_key TEXT PRIMARY KEY,
    contract_award_unique_key TEXT NOT NULL,
    award_id_piid TEXT NOT NULL,
    parent_award_id_piid TEXT,
    modification_number TEXT NOT NULL,
    transaction_number TEXT,
    action_date TEXT NOT NULL,
    fiscal_year INTEGER NOT NULL,
    fiscal_month TEXT NOT NULL,
    federal_action_obligation REAL NOT NULL,
    total_dollars_obligated_snapshot REAL,
    current_total_value_snapshot REAL,
    potential_total_value_snapshot REAL,
    base_and_all_options_delta REAL,
    awarding_agency_name TEXT,
    awarding_sub_agency_name TEXT,
    awarding_office_name TEXT,
    funding_sub_agency_name TEXT,
    supplier_id TEXT NOT NULL,
    recipient_state TEXT,
    recipient_country TEXT,
    psc_code TEXT,
    naics_code TEXT,
    naics_description TEXT,
    award_type TEXT,
    contract_pricing_type TEXT,
    extent_competed TEXT,
    number_of_offers_received REAL,
    period_of_performance_start_date TEXT,
    period_of_performance_current_end_date TEXT,
    award_description TEXT,
    source_file TEXT NOT NULL,
    FOREIGN KEY (psc_code) REFERENCES psc_reference(psc_code)
);

CREATE INDEX IF NOT EXISTS idx_tx_award_key ON transactions(contract_award_unique_key);
CREATE INDEX IF NOT EXISTS idx_tx_award_id ON transactions(award_id_piid);
CREATE INDEX IF NOT EXISTS idx_tx_fy ON transactions(fiscal_year);
CREATE INDEX IF NOT EXISTS idx_tx_month ON transactions(fiscal_month);
CREATE INDEX IF NOT EXISTS idx_tx_psc ON transactions(psc_code);
CREATE INDEX IF NOT EXISTS idx_tx_supplier ON transactions(supplier_id);
CREATE INDEX IF NOT EXISTS idx_tx_action_date ON transactions(action_date);

-- Contract-level roll-up table (keyed by contract_award_unique_key to avoid PIID collisions):
-- Avoids double counting modifications!
--   total_obligated_value = SUM(federal_action_obligation) across distinct transactions in covered period
--   latest_cumulative_obligated = snapshot total_dollars_obligated from latest action (NOT summed!)
--   latest_ceiling_value  = snapshot potential_total_value_of_award from latest action (NOT summed!)
CREATE TABLE IF NOT EXISTS contracts (
    contract_award_unique_key TEXT PRIMARY KEY,
    award_id_piid TEXT NOT NULL,
    parent_award_id_piid TEXT,
    supplier_id TEXT NOT NULL,
    recipient_state TEXT,
    recipient_country TEXT,
    awarding_office_name TEXT,
    psc_code TEXT,
    psc_name TEXT,
    psc_category TEXT,
    psc_level2_category TEXT,
    naics_code TEXT,
    naics_description TEXT,
    award_type TEXT,
    contract_pricing_type TEXT,
    extent_competed TEXT,
    first_action_date TEXT NOT NULL,
    latest_action_date TEXT NOT NULL,
    latest_fiscal_year INTEGER NOT NULL,
    latest_modification_number TEXT,
    transaction_count INTEGER NOT NULL,
    modification_count INTEGER NOT NULL,
    total_obligated_value REAL NOT NULL,
    latest_cumulative_obligated REAL,
    latest_current_value REAL,
    latest_ceiling_value REAL,
    deobligation_tx_count INTEGER NOT NULL,
    pop_start_date TEXT,
    pop_current_end_date TEXT,
    award_description TEXT,
    has_psc_match INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_contracts_piid ON contracts(award_id_piid);
CREATE INDEX IF NOT EXISTS idx_contracts_fy ON contracts(latest_fiscal_year);
CREATE INDEX IF NOT EXISTS idx_contracts_psc_cat ON contracts(psc_category);
CREATE INDEX IF NOT EXISTS idx_contracts_supplier ON contracts(supplier_id);
CREATE INDEX IF NOT EXISTS idx_contracts_end_date ON contracts(pop_current_end_date);

-- Anomaly / Review flags table ("needs review" — never labeled fraud)
CREATE TABLE IF NOT EXISTS review_flags (
    contract_award_unique_key TEXT PRIMARY KEY,
    award_id_piid TEXT NOT NULL,
    iso_forest_score REAL NOT NULL,
    iso_forest_flag INTEGER NOT NULL,
    rule_flag INTEGER NOT NULL,
    review_status TEXT NOT NULL,
    review_reasons TEXT NOT NULL,
    flagged_by TEXT NOT NULL,
    generated_at_utc TEXT NOT NULL,
    FOREIGN KEY (contract_award_unique_key) REFERENCES contracts(contract_award_unique_key)
);

-- Pipeline run metadata
CREATE TABLE IF NOT EXISTS pipeline_metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
