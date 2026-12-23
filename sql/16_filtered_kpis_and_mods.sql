-- Parameterised KPI & Modification Hygiene summary (filtered by sidebar criteria)
SELECT
    COUNT(*) AS contract_count,
    COALESCE(SUM(c.transaction_count), 0) AS transaction_count,
    COALESCE(SUM(c.modification_count), 0) AS modification_count,
    COALESCE(SUM(CASE WHEN c.modification_count > 0 THEN 1 ELSE 0 END), 0) AS contracts_with_mods,
    COALESCE(SUM(c.has_psc_match), 0) AS contracts_with_psc_match,
    ROUND(COALESCE(SUM(c.total_obligated_value), 0), 2) AS net_obligations_this_period_usd,
    ROUND(COALESCE(SUM(c.latest_cumulative_obligated), 0), 2) AS cumulative_award_value_deduped_usd,
    ROUND(COALESCE(SUM(c.latest_ceiling_value), 0), 2) AS latest_potential_ceiling_deduped_usd,
    ROUND(COALESCE((
        SELECT SUM(COALESCE(t.total_dollars_obligated_snapshot, 0))
        FROM transactions t
        INNER JOIN contracts c2
            ON t.contract_award_unique_key = c2.contract_award_unique_key
        LEFT JOIN review_flags r2
            ON c2.contract_award_unique_key = r2.contract_award_unique_key
        WHERE (:fiscal_year IS NULL OR c2.latest_fiscal_year = :fiscal_year)
          AND (:psc_category IS NULL OR c2.psc_category = :psc_category)
          AND (:award_type IS NULL OR c2.award_type = :award_type)
          AND (:review_only = 0 OR COALESCE(r2.review_status, 'normal') = 'needs review')
          AND (:min_value IS NULL OR c2.total_obligated_value >= :min_value)
    ), 0), 2) AS naive_double_counted_cumulative_usd,
    COALESCE(SUM(CASE WHEN COALESCE(r.iso_forest_flag, 0) = 1 THEN 1 ELSE 0 END), 0) AS iso_forest_flagged,
    COALESCE(SUM(CASE WHEN COALESCE(r.rule_flag, 0) = 1 THEN 1 ELSE 0 END), 0) AS rule_flagged,
    COALESCE(SUM(CASE WHEN COALESCE(r.iso_forest_flag, 0) = 1 AND COALESCE(r.rule_flag, 0) = 1 THEN 1 ELSE 0 END), 0) AS both_flagged,
    COALESCE(SUM(CASE WHEN COALESCE(r.review_status, 'normal') = 'needs review' THEN 1 ELSE 0 END), 0) AS total_needs_review,
    COUNT(DISTINCT c.supplier_id) AS unique_suppliers
FROM contracts c
LEFT JOIN review_flags r
    ON c.contract_award_unique_key = r.contract_award_unique_key
WHERE (:fiscal_year IS NULL OR c.latest_fiscal_year = :fiscal_year)
  AND (:psc_category IS NULL OR c.psc_category = :psc_category)
  AND (:award_type IS NULL OR c.award_type = :award_type)
  AND (:review_only = 0 OR COALESCE(r.review_status, 'normal') = 'needs review')
  AND (:min_value IS NULL OR c.total_obligated_value >= :min_value);
