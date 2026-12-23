-- Parameterised Needs-Review Queue (filtered by sidebar criteria)
SELECT
    c.contract_award_unique_key,
    c.award_id_piid,
    c.supplier_id,
    c.psc_code,
    c.psc_category,
    c.award_type,
    c.extent_competed,
    c.latest_fiscal_year,
    c.latest_action_date,
    c.pop_current_end_date,
    c.transaction_count,
    c.modification_count,
    c.deobligation_tx_count,
    ROUND(c.total_obligated_value, 2) AS total_obligated_value,
    ROUND(c.latest_ceiling_value, 2) AS latest_ceiling_value,
    r.iso_forest_score,
    r.iso_forest_flag,
    r.rule_flag,
    r.flagged_by,
    r.review_status,
    r.review_reasons
FROM review_flags r
INNER JOIN contracts c
    ON c.contract_award_unique_key = r.contract_award_unique_key
WHERE r.review_status = 'needs review'
  AND (:fiscal_year IS NULL OR c.latest_fiscal_year = :fiscal_year)
  AND (:psc_category IS NULL OR c.psc_category = :psc_category)
  AND (:award_type IS NULL OR c.award_type = :award_type)
  AND (:min_value IS NULL OR c.total_obligated_value >= :min_value)
ORDER BY r.iso_forest_score ASC, c.total_obligated_value DESC;
