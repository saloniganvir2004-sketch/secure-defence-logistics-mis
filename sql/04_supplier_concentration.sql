-- Supplier concentration using pseudonymised supplier_id only
SELECT
    t.supplier_id,
    COUNT(DISTINCT t.contract_award_unique_key) AS contract_count,
    COUNT(*) AS transaction_count,
    ROUND(SUM(t.federal_action_obligation), 2) AS net_obligations_usd,
    ROUND(
        100.0 * SUM(t.federal_action_obligation) /
        NULLIF((SELECT SUM(federal_action_obligation) FROM transactions), 0),
        4
    ) AS share_pct,
    MAX(t.recipient_state) AS primary_state,
    MAX(t.recipient_country) AS primary_country
FROM transactions t
GROUP BY t.supplier_id
HAVING SUM(t.federal_action_obligation) != 0
ORDER BY net_obligations_usd DESC;
