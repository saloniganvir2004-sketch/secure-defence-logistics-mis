-- Category mix joined with official Acquisition.gov PSC reference table
SELECT
    COALESCE(p.psc_category, 'Unmatched / Missing PSC') AS psc_category,
    COUNT(DISTINCT t.contract_award_unique_key) AS contract_count,
    COUNT(DISTINCT t.supplier_id) AS supplier_count,
    COUNT(*) AS transaction_count,
    ROUND(SUM(t.federal_action_obligation), 2) AS net_obligations_usd,
    ROUND(
        100.0 * SUM(t.federal_action_obligation) /
        NULLIF((SELECT SUM(federal_action_obligation) FROM transactions), 0),
        2
    ) AS pct_of_total_obligations
FROM transactions t
LEFT JOIN psc_reference p
    ON t.psc_code = p.psc_code
GROUP BY COALESCE(p.psc_category, 'Unmatched / Missing PSC')
ORDER BY net_obligations_usd DESC;
