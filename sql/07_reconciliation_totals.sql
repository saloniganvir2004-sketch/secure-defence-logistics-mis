-- Core reconciliation query for DB-level totals
SELECT
    (SELECT COUNT(*) FROM transactions) AS tx_row_count,
    (SELECT COUNT(DISTINCT transaction_key) FROM transactions) AS distinct_tx_key_count,
    (SELECT COUNT(*) FROM contracts) AS contract_count,
    (SELECT COUNT(DISTINCT supplier_id) FROM transactions) AS supplier_count,
    (SELECT COUNT(*) FROM psc_reference) AS psc_reference_count,
    (SELECT COUNT(*) FROM contracts WHERE has_psc_match = 1) AS contracts_with_psc_match,
    (SELECT ROUND(SUM(federal_action_obligation), 2) FROM transactions) AS tx_total_obligations_usd,
    (SELECT ROUND(SUM(total_obligated_value), 2) FROM contracts) AS contracts_total_obligations_usd,
    ROUND(
        (SELECT SUM(federal_action_obligation) FROM transactions) -
        (SELECT SUM(total_obligated_value) FROM contracts),
        2
    ) AS internal_diff_usd;
