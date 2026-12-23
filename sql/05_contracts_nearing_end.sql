-- Contracts nearing period-of-performance end date (parameterised reference date and horizon)
SELECT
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
WHERE c.pop_current_end_date IS NOT NULL
  AND c.pop_current_end_date != ''
  AND date(c.pop_current_end_date) >= date(:ref_date)
  AND date(c.pop_current_end_date) <= date(:ref_date, '+' || :horizon_days || ' days')
ORDER BY c.pop_current_end_date ASC, c.total_obligated_value DESC;
