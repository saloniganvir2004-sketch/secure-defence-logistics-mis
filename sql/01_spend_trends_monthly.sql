-- Monthly obligation spend trend (from deduplicated transactions to avoid double counting)
SELECT
    t.fiscal_month,
    t.fiscal_year,
    COUNT(DISTINCT t.contract_award_unique_key) AS active_contracts,
    COUNT(*) AS transaction_count,
    ROUND(SUM(t.federal_action_obligation), 2) AS net_obligations_usd,
    ROUND(SUM(CASE WHEN t.federal_action_obligation > 0 THEN t.federal_action_obligation ELSE 0 END), 2) AS positive_obligations_usd,
    ROUND(SUM(CASE WHEN t.federal_action_obligation < 0 THEN t.federal_action_obligation ELSE 0 END), 2) AS deobligations_usd
FROM transactions t
GROUP BY t.fiscal_month, t.fiscal_year
ORDER BY t.fiscal_month ASC;
