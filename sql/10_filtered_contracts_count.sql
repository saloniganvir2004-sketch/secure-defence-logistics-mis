-- Parameterised true count of contracts matching sidebar filters
SELECT COUNT(*) AS total_matching_contracts
FROM contracts c
LEFT JOIN review_flags r
    ON c.contract_award_unique_key = r.contract_award_unique_key
WHERE (:fiscal_year IS NULL OR c.latest_fiscal_year = :fiscal_year)
  AND (:psc_category IS NULL OR c.psc_category = :psc_category)
  AND (:award_type IS NULL OR c.award_type = :award_type)
  AND (:review_only = 0 OR COALESCE(r.review_status, 'normal') = 'needs review')
  AND (:min_value IS NULL OR c.total_obligated_value >= :min_value);
