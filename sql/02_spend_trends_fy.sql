-- Fiscal year obligation spend trend and contract modification volume
SELECT
    t.fiscal_year,
    COUNT(DISTINCT t.contract_award_unique_key) AS unique_contracts,
    COUNT(DISTINCT t.supplier_id) AS unique_suppliers,
    COUNT(*) AS transaction_count,
    SUM(CASE WHEN t.modification_number != '0' AND t.modification_number != '' THEN 1 ELSE 0 END) AS modification_transactions,
    ROUND(SUM(t.federal_action_obligation), 2) AS net_obligations_usd,
    ROUND(AVG(t.federal_action_obligation), 2) AS avg_transaction_usd
FROM transactions t
GROUP BY t.fiscal_year
ORDER BY t.fiscal_year ASC;
