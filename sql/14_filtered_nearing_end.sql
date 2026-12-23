-- Parameterised contracts nearing end date (filtered by sidebar criteria + horizon)
SELECT
    c.contract_award_unique_key,
    c.award_id_piid,
    c.supplier_id,
    c.psc_code,
    c.psc_category,
    c.award_type,
    c.awarding_office_name,
    c.pop_start_date,
    c.pop_current_end_date,
    CAST(julianday(c.pop_current_end_date) - julianday(:ref_date) AS INTEGER) AS days_remaining,
    ROUND(c.total_obligated_value, 2) AS total_obligated_value,
    ROUND(c.latest_ceiling_value, 2) AS latest_ceiling_value,
    c.modification_count
FROM contracts c
LEFT JOIN review_flags r
    ON c.contract_award_unique_key = r.contract_award_unique_key
WHERE c.pop_current_end_date IS NOT NULL
  AND c.pop_current_end_date != ''
  AND date(c.pop_current_end_date) >= date(:ref_date)
  AND date(c.pop_current_end_date) <= date(:ref_date, '+' || :horizon_days || ' days')
  AND (:fiscal_year IS NULL OR c.latest_fiscal_year = :fiscal_year)
  AND (:psc_category IS NULL OR c.psc_category = :psc_category)
  AND (:award_type IS NULL OR c.award_type = :award_type)
  AND (:review_only = 0 OR COALESCE(r.review_status, 'normal') = 'needs review')
  AND (:min_value IS NULL OR c.total_obligated_value >= :min_value)
ORDER BY c.pop_current_end_date ASC, c.total_obligated_value DESC;
