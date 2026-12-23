-- Parameterised category mix (filtered by sidebar contract criteria)
SELECT
    COALESCE(c.psc_category, 'Unmatched / Missing PSC') AS psc_category,
    COUNT(*) AS contract_count,
    COUNT(DISTINCT c.supplier_id) AS supplier_count,
    SUM(c.transaction_count) AS transaction_count,
    ROUND(SUM(c.total_obligated_value), 2) AS net_obligations_usd,
    ROUND(
        100.0 * SUM(c.total_obligated_value) /
        NULLIF((
            SELECT SUM(c2.total_obligated_value)
            FROM contracts c2
            LEFT JOIN review_flags r2
                ON c2.contract_award_unique_key = r2.contract_award_unique_key
            WHERE (:fiscal_year IS NULL OR c2.latest_fiscal_year = :fiscal_year)
              AND (:psc_category IS NULL OR c2.psc_category = :psc_category)
              AND (:award_type IS NULL OR c2.award_type = :award_type)
              AND (:review_only = 0 OR COALESCE(r2.review_status, 'normal') = 'needs review')
              AND (:min_value IS NULL OR c2.total_obligated_value >= :min_value)
        ), 0),
        2
    ) AS pct_of_total_obligations
FROM contracts c
LEFT JOIN review_flags r
    ON c.contract_award_unique_key = r.contract_award_unique_key
WHERE (:fiscal_year IS NULL OR c.latest_fiscal_year = :fiscal_year)
  AND (:psc_category IS NULL OR c.psc_category = :psc_category)
  AND (:award_type IS NULL OR c.award_type = :award_type)
  AND (:review_only = 0 OR COALESCE(r.review_status, 'normal') = 'needs review')
  AND (:min_value IS NULL OR c.total_obligated_value >= :min_value)
GROUP BY COALESCE(c.psc_category, 'Unmatched / Missing PSC')
ORDER BY net_obligations_usd DESC;
