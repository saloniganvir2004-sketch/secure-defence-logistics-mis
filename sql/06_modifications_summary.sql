-- Modification impact summary: compares true delta sums vs naive snapshot sums
-- Demonstrates why summing award-level snapshot columns double-counts modifications
SELECT
    COUNT(*) AS total_contracts,
    SUM(transaction_count) AS total_transactions,
    SUM(modification_count) AS total_modifications,
    SUM(CASE WHEN modification_count > 0 THEN 1 ELSE 0 END) AS contracts_with_mods,
    ROUND(SUM(total_obligated_value), 2) AS period_net_obligations_usd,
    ROUND((SELECT SUM(federal_action_obligation) FROM transactions), 2) AS tx_sum_obligations_usd,
    ROUND((SELECT SUM(COALESCE(total_dollars_obligated_snapshot, 0)) FROM transactions), 2) AS naive_double_counted_total_obligated_usd,
    ROUND(SUM(COALESCE(latest_cumulative_obligated, 0)), 2) AS deduped_latest_cumulative_obligated_usd,
    ROUND(SUM(COALESCE(latest_ceiling_value, 0)), 2) AS deduped_latest_potential_ceiling_usd,
    ROUND((SELECT SUM(COALESCE(potential_total_value_snapshot, 0)) FROM transactions), 2) AS naive_double_counted_ceiling_usd
FROM contracts;
