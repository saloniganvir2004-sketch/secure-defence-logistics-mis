-- Parameterised monthly obligations (filtered by sidebar contract criteria)
SELECT
    t.fiscal_month,
    t.fiscal_year,
    COUNT(DISTINCT t.contract_award_unique_key) AS active_contracts,
    COUNT(*) AS transaction_count,
    ROUND(SUM(t.federal_action_obligation), 2) AS net_obligations_usd,
    ROUND(SUM(CASE WHEN t.federal_action_obligation > 0 THEN t.federal_action_obligation ELSE 0 END), 2) AS positive_obligations_usd,
    ROUND(SUM(CASE WHEN t.federal_action_obligation < 0 THEN t.federal_action_obligation ELSE 0 END), 2) AS deobligations_usd
FROM transactions t
INNER JOIN contracts c
    ON t.contract_award_unique_key = c.contract_award_unique_key
LEFT JOIN review_flags r
    ON c.contract_award_unique_key = r.contract_award_unique_key
WHERE (:fiscal_year IS NULL OR c.latest_fiscal_year = :fiscal_year)
  AND (:psc_category IS NULL OR c.psc_category = :psc_category)
  AND (:award_type IS NULL OR c.award_type = :award_type)
  AND (:review_only = 0 OR COALESCE(r.review_status, 'normal') = 'needs review')
  AND (:min_value IS NULL OR c.total_obligated_value >= :min_value)
GROUP BY t.fiscal_month, t.fiscal_year
ORDER BY t.fiscal_month ASC;
