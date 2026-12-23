-- Parameterised filtered contracts query for Streamlit dashboard
SELECT
    c.contract_award_unique_key,
    c.award_id_piid,
    c.supplier_id,
    c.psc_code,
    c.psc_name,
    c.psc_category,
    c.psc_level2_category,
    c.award_type,
    c.extent_competed,
    c.awarding_office_name,
    c.recipient_state,
    c.latest_fiscal_year,
    c.first_action_date,
    c.latest_action_date,
    c.pop_current_end_date,
    c.transaction_count,
    c.modification_count,
    c.deobligation_tx_count,
    ROUND(c.total_obligated_value, 2) AS total_obligated_value,
    ROUND(c.latest_ceiling_value, 2) AS latest_ceiling_value,
    COALESCE(r.review_status, 'normal') AS review_status,
    COALESCE(r.iso_forest_flag, 0) AS iso_forest_flag,
    COALESCE(r.rule_flag, 0) AS rule_flag,
    COALESCE(r.iso_forest_score, 0.0) AS iso_forest_score,
    COALESCE(r.review_reasons, '') AS review_reasons
FROM contracts c
LEFT JOIN review_flags r
    ON c.contract_award_unique_key = r.contract_award_unique_key
WHERE (:fiscal_year IS NULL OR c.latest_fiscal_year = :fiscal_year)
  AND (:psc_category IS NULL OR c.psc_category = :psc_category)
  AND (:award_type IS NULL OR c.award_type = :award_type)
  AND (:review_only = 0 OR COALESCE(r.review_status, 'normal') = 'needs review')
  AND (:min_value IS NULL OR c.total_obligated_value >= :min_value)
ORDER BY c.total_obligated_value DESC
LIMIT :limit_rows;
