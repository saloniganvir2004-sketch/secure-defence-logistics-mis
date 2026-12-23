"""Stage 3 & 4: Analytics and Anomaly Detection (Isolation Forest vs Rule Baseline).

All aggregate queries are loaded from separate .sql files inside sql/.
Flags always carry review_status = 'needs review' — NEVER labeled fraud.
Every flag includes human-readable reason data derived from actual contract metrics.
"""
from __future__ import annotations

import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.preprocessing import StandardScaler

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config.settings import (
    ANOMALY_SUMMARY_PATH,
    DB_PATH,
    ISO_FOREST_CONTAMINATION,
    ISO_FOREST_RANDOM_STATE,
    NEARING_END_DAYS,
    RULE_HIGH_VALUE_QUANTILE,
    RULE_MOD_COUNT_THRESHOLD,
    RULE_ZSCORE_THRESHOLD,
    SQL_DIR,
)


def run_sql_file(
    conn: sqlite3.Connection,
    filename: str,
    params: dict[str, Any] | None = None,
) -> pd.DataFrame:
    """Execute a parameterised .sql file from sql/ and return a DataFrame."""
    sql_path = SQL_DIR / filename
    if not sql_path.exists():
        raise FileNotFoundError(f"SQL file not found: {sql_path}")
    query = sql_path.read_text(encoding="utf-8")
    return pd.read_sql_query(query, conn, params=params or {})


def compute_hhi_and_concentration(supplier_df: pd.DataFrame) -> dict[str, Any]:
    """Compute Herfindahl-Hirschman Index (HHI) and CR5/CR10/CR20 on positive spend."""
    pos = supplier_df[supplier_df["net_obligations_usd"] > 0].copy()
    if pos.empty:
        return {"hhi": 0.0, "cr5_pct": 0.0, "cr10_pct": 0.0, "cr20_pct": 0.0, "positive_supplier_count": 0}
    total_pos = float(pos["net_obligations_usd"].sum())
    pos["pos_share_pct"] = (pos["net_obligations_usd"] / total_pos) * 100.0
    pos = pos.sort_values("pos_share_pct", ascending=False)
    hhi = float((pos["pos_share_pct"] ** 2).sum())
    return {
        "positive_supplier_count": int(len(pos)),
        "total_positive_obligations_usd": round(total_pos, 2),
        "hhi": round(hhi, 2),
        "cr5_pct": round(float(pos["pos_share_pct"].head(5).sum()), 2),
        "cr10_pct": round(float(pos["pos_share_pct"].head(10).sum()), 2),
        "cr20_pct": round(float(pos["pos_share_pct"].head(20).sum()), 2),
        "interpretation": (
            "Unconcentrated (<1,500)" if hhi < 1500
            else "Moderately concentrated (1,500-2,500)" if hhi <= 2500
            else "Highly concentrated (>2,500)"
        ),
    }


def _safe_duration_days(start_series: pd.Series, end_series: pd.Series) -> pd.Series:
    start_dt = pd.to_datetime(start_series, errors="coerce")
    end_dt = pd.to_datetime(end_series, errors="coerce")
    diff = (end_dt - start_dt).dt.days
    return diff.clip(lower=0)


def run_anomaly_detection(db_path: Path | None = None) -> dict[str, Any]:
    """Run Isolation Forest and compare against a transparent rule-based baseline.

    Stores results in the SQLite `review_flags` table and writes `anomaly_summary.json`.
    All flagged rows are strictly marked 'needs review' (never 'fraud').
    """
    target_db = db_path or DB_PATH
    conn = sqlite3.connect(target_db)
    try:
        df = pd.read_sql_query(
            """
            SELECT
                contract_award_unique_key,
                award_id_piid,
                supplier_id,
                psc_code,
                psc_category,
                extent_competed,
                total_obligated_value,
                latest_ceiling_value,
                transaction_count,
                modification_count,
                deobligation_tx_count,
                pop_start_date,
                pop_current_end_date
            FROM contracts
            """,
            conn,
        )
        if df.empty:
            raise ValueError("Cannot run anomaly detection: contracts table is empty.")

        # Feature engineering (purely numeric, no imputation of financial amounts)
        df["abs_obligated"] = df["total_obligated_value"].abs()
        df["log_abs_obligated"] = np.log1p(df["abs_obligated"])
        df["is_negative_net"] = (df["total_obligated_value"] < 0).astype(int)
        df["mod_count"] = df["modification_count"].fillna(0).astype(float)
        df["tx_count"] = df["transaction_count"].fillna(1).astype(float)
        df["deob_count"] = df["deobligation_tx_count"].fillna(0).astype(float)
        df["deob_ratio"] = np.where(df["tx_count"] > 0, df["deob_count"] / df["tx_count"], 0.0)
        df["ceiling_ratio"] = np.where(
            df["latest_ceiling_value"].notna() & (df["latest_ceiling_value"] > 0),
            df["total_obligated_value"] / df["latest_ceiling_value"],
            0.0,
        )
        df["ceiling_ratio_clipped"] = df["ceiling_ratio"].clip(-5.0, 10.0)
        df["duration_days"] = _safe_duration_days(df["pop_start_date"], df["pop_current_end_date"])
        duration_median = float(df["duration_days"].dropna().median()) if df["duration_days"].notna().any() else 0.0
        df["duration_days_model"] = df["duration_days"].fillna(duration_median)

        # Category-level robust z-score on log(1 + |total_obligated_value|)
        cat_stats = df.groupby("psc_category")["log_abs_obligated"].agg(["median", "std"]).reset_index()
        cat_stats.columns = ["psc_category", "cat_median_log", "cat_std_log"]
        df = df.merge(cat_stats, on="psc_category", how="left")
        df["cat_zscore"] = np.where(
            df["cat_std_log"].fillna(0) > 0,
            (df["log_abs_obligated"] - df["cat_median_log"]) / df["cat_std_log"],
            0.0,
        )

        # ------------------------------------------------------------------
        # 1. Transparent Rule Baseline
        # ------------------------------------------------------------------
        high_val_threshold = float(df["total_obligated_value"].quantile(RULE_HIGH_VALUE_QUANTILE))
        rule_high_val = df["total_obligated_value"] >= high_val_threshold
        rule_high_mods = df["mod_count"] >= RULE_MOD_COUNT_THRESHOLD
        rule_exceed_ceiling = (
            df["latest_ceiling_value"].notna()
            & (df["latest_ceiling_value"] > 0)
            & (df["total_obligated_value"] > df["latest_ceiling_value"] * 1.10)
        )
        rule_cat_outlier = df["cat_zscore"].abs() >= RULE_ZSCORE_THRESHOLD
        rule_neg_large = df["total_obligated_value"] < -100_000

        df["rule_flag"] = (
            rule_high_val | rule_high_mods | rule_exceed_ceiling | rule_cat_outlier | rule_neg_large
        ).astype(int)

        # ------------------------------------------------------------------
        # 2. Isolation Forest Model
        # ------------------------------------------------------------------
        feature_cols = [
            "log_abs_obligated",
            "is_negative_net",
            "mod_count",
            "deob_ratio",
            "ceiling_ratio_clipped",
            "duration_days_model",
            "cat_zscore",
        ]
        X = df[feature_cols].fillna(0.0).to_numpy(dtype=float)
        scaler = StandardScaler()
        X_scaled = scaler.fit_transform(X)

        iso = IsolationForest(
            n_estimators=200,
            contamination=ISO_FOREST_CONTAMINATION,
            random_state=ISO_FOREST_RANDOM_STATE,
            n_jobs=1,
        )
        preds = iso.fit_predict(X_scaled)
        scores = iso.decision_function(X_scaled)

        df["iso_forest_score"] = np.round(scores, 6)
        df["iso_forest_flag"] = (preds == -1).astype(int)

        # Compute feature z-scores for explaining Isolation Forest flags
        feat_means = X.mean(axis=0)
        feat_stds = np.where(X.std(axis=0) == 0, 1.0, X.std(axis=0))
        z_mat = (X - feat_means) / feat_stds
        feat_labels = {
            "log_abs_obligated": "unusual obligation magnitude",
            "is_negative_net": "negative net obligation (net deobligation)",
            "mod_count": "high modification count",
            "deob_ratio": "high share of deobligation transactions",
            "ceiling_ratio_clipped": "obligation-to-ceiling ratio outlier",
            "duration_days_model": "unusual contract duration",
            "cat_zscore": "value far from PSC category peers",
        }

        now_utc = datetime.now(timezone.utc).isoformat()
        rows_to_insert = []
        for idx, row in df.iterrows():
            reasons: list[str] = []
            if rule_high_val.iloc[idx]:
                reasons.append(
                    f"Rule: obligation (${row['total_obligated_value']:,.2f}) >= p99 threshold (${high_val_threshold:,.2f})"
                )
            if rule_high_mods.iloc[idx]:
                reasons.append(
                    f"Rule: {int(row['mod_count'])} modifications (>= {RULE_MOD_COUNT_THRESHOLD})"
                )
            if rule_exceed_ceiling.iloc[idx]:
                reasons.append(
                    f"Rule: obligated (${row['total_obligated_value']:,.2f}) > 110% of latest ceiling (${row['latest_ceiling_value']:,.2f})"
                )
            if rule_cat_outlier.iloc[idx]:
                reasons.append(
                    f"Rule: PSC category z-score={row['cat_zscore']:.2f} (|z| >= {RULE_ZSCORE_THRESHOLD})"
                )
            if rule_neg_large.iloc[idx]:
                reasons.append(
                    f"Rule: large negative net obligation (${row['total_obligated_value']:,.2f})"
                )

            if row["iso_forest_flag"] == 1:
                # Report top 2 contributing feature deviations
                abs_z = np.abs(z_mat[idx])
                top_idx = np.argsort(abs_z)[::-1][:2]
                drivers = [
                    f"{feat_labels[feature_cols[j]]} (z={z_mat[idx, j]:+.1f})"
                    for j in top_idx
                ]
                reasons.append(
                    f"IsolationForest: score={row['iso_forest_score']:.4f}; drivers: {', '.join(drivers)}"
                )

            iso_f = int(row["iso_forest_flag"])
            rul_f = int(row["rule_flag"])
            if iso_f and rul_f:
                flagged_by = "both"
                status = "needs review"
            elif iso_f:
                flagged_by = "isolation_forest"
                status = "needs review"
            elif rul_f:
                flagged_by = "rule_baseline"
                status = "needs review"
            else:
                flagged_by = "none"
                status = "normal"

            rows_to_insert.append(
                (
                    row["contract_award_unique_key"],
                    row["award_id_piid"],
                    float(row["iso_forest_score"]),
                    iso_f,
                    rul_f,
                    status,
                    " | ".join(reasons) if reasons else "Within normal statistical & rule bounds",
                    flagged_by,
                    now_utc,
                )
            )

        conn.execute("DELETE FROM review_flags")
        conn.executemany(
            """
            INSERT INTO review_flags (
                contract_award_unique_key, award_id_piid, iso_forest_score, iso_forest_flag, rule_flag,
                review_status, review_reasons, flagged_by, generated_at_utc
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows_to_insert,
        )
        conn.commit()

        both_n = int(((df["iso_forest_flag"] == 1) & (df["rule_flag"] == 1)).sum())
        iso_only_n = int(((df["iso_forest_flag"] == 1) & (df["rule_flag"] == 0)).sum())
        rule_only_n = int(((df["iso_forest_flag"] == 0) & (df["rule_flag"] == 1)).sum())
        total_flagged = both_n + iso_only_n + rule_only_n

        # Overlap metrics (Jaccard similarity & rule recall/precision view — descriptive only, no ground truth fraud labels)
        union_n = total_flagged
        summary = {
            "generated_at_utc": now_utc,
            "disclaimer": (
                "All flags indicate 'needs review' based on statistical or rule-based extremity ONLY. "
                "This dataset contains NO fraud labels; flags must NEVER be interpreted as fraud."
            ),
            "total_contracts_scored": int(len(df)),
            "isolation_forest": {
                "contamination": ISO_FOREST_CONTAMINATION,
                "random_state": ISO_FOREST_RANDOM_STATE,
                "features": feature_cols,
                "flagged_count": int(df["iso_forest_flag"].sum()),
                "flagged_pct": round(100.0 * float(df["iso_forest_flag"].mean()), 2),
            },
            "rule_baseline": {
                "high_value_p99_usd": round(high_val_threshold, 2),
                "mod_count_threshold": RULE_MOD_COUNT_THRESHOLD,
                "cat_zscore_threshold": RULE_ZSCORE_THRESHOLD,
                "flagged_count": int(df["rule_flag"].sum()),
                "flagged_pct": round(100.0 * float(df["rule_flag"].mean()), 2),
            },
            "comparison": {
                "flagged_by_both": both_n,
                "isolation_forest_only": iso_only_n,
                "rule_baseline_only": rule_only_n,
                "total_needs_review": total_flagged,
                "jaccard_overlap": round(both_n / union_n, 4) if union_n else 0.0,
            },
        }
        ANOMALY_SUMMARY_PATH.write_text(json.dumps(summary, indent=2), encoding="utf-8")
        return summary
    finally:
        conn.close()


def format_month_label(ym: str) -> str:
    """Convert 'YYYY-MM' into a clean categorical label like 'Sep 2026'."""
    if not ym or len(str(ym)) < 7:
        return str(ym)
    try:
        return datetime.strptime(str(ym)[:7], "%Y-%m").strftime("%b %Y")
    except ValueError:
        return str(ym)


def get_filtered_analytics_bundle(
    fiscal_year: int | None = None,
    psc_category: str | None = None,
    award_type: str | None = None,
    review_only: bool = False,
    min_value: float | None = None,
    horizon_days: int = NEARING_END_DAYS,
    ref_date: str | None = None,
    limit_rows: int = 1000,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Run all parameterised filtered .sql queries consistently for every KPI, chart & table."""
    target_db = db_path or DB_PATH
    conn = sqlite3.connect(target_db)
    try:
        if ref_date is None:
            row = conn.execute("SELECT MAX(latest_action_date) FROM contracts").fetchone()
            ref_date = row[0] if row and row[0] else datetime.now(timezone.utc).strftime("%Y-%m-%d")

        base_params = {
            "fiscal_year": fiscal_year,
            "psc_category": psc_category,
            "award_type": award_type,
            "review_only": 1 if review_only else 0,
            "min_value": min_value,
        }

        true_count_df = run_sql_file(conn, "10_filtered_contracts_count.sql", params=base_params)
        true_match_count = int(true_count_df.iloc[0]["total_matching_contracts"])

        kpis_df = run_sql_file(conn, "16_filtered_kpis_and_mods.sql", params=base_params)
        kpis = kpis_df.iloc[0].to_dict() if not kpis_df.empty else {}

        monthly = run_sql_file(conn, "11_filtered_monthly_spend.sql", params=base_params)
        if not monthly.empty:
            monthly["month_label"] = monthly["fiscal_month"].map(format_month_label)
        else:
            monthly["month_label"] = pd.Series(dtype=str)

        category = run_sql_file(conn, "12_filtered_category_mix.sql", params=base_params)
        suppliers = run_sql_file(conn, "13_filtered_supplier_concentration.sql", params=base_params)
        concentration = compute_hhi_and_concentration(suppliers)

        nearing = run_sql_file(
            conn,
            "14_filtered_nearing_end.sql",
            params={**base_params, "ref_date": ref_date, "horizon_days": int(horizon_days)},
        )

        # Note: if review_only is checked, review queue already contains only 'needs review' rows.
        review_q = run_sql_file(
            conn,
            "15_filtered_review_queue.sql",
            params={
                "fiscal_year": fiscal_year,
                "psc_category": psc_category,
                "award_type": award_type,
                "min_value": min_value,
            },
        )

        filtered_contracts = run_sql_file(
            conn,
            "08_filtered_contracts.sql",
            params={**base_params, "limit_rows": int(limit_rows)},
        )

        # Compute filtered Jaccard overlap from KPI counts
        iso_n = int(kpis.get("iso_forest_flagged", 0))
        rule_n = int(kpis.get("rule_flagged", 0))
        both_n = int(kpis.get("both_flagged", 0))
        union_n = int(kpis.get("total_needs_review", 0))
        kpis["jaccard_overlap"] = round(both_n / union_n, 4) if union_n else 0.0
        kpis["psc_match_rate_pct"] = (
            round(100.0 * int(kpis.get("contracts_with_psc_match", 0)) / int(kpis["contract_count"]), 2)
            if int(kpis.get("contract_count", 0)) > 0
            else 0.0
        )

        return {
            "filters": base_params,
            "ref_date": ref_date,
            "horizon_days": int(horizon_days),
            "true_match_count": true_match_count,
            "limit_rows": int(limit_rows),
            "kpis": kpis,
            "monthly_spend": monthly,
            "category_mix": category,
            "supplier_concentration_df": suppliers,
            "supplier_concentration_metrics": concentration,
            "nearing_end": nearing,
            "review_queue": review_q,
            "filtered_contracts": filtered_contracts,
        }
    finally:
        conn.close()


def get_full_analytics_bundle(
    db_path: Path | None = None,
    ref_date: str | None = None,
    horizon_days: int = NEARING_END_DAYS,
) -> dict[str, Any]:
    """Run all analysis .sql files and return structured DataFrames & KPIs."""
    target_db = db_path or DB_PATH
    conn = sqlite3.connect(target_db)
    try:
        # Determine reference date from latest action_date in DB when not provided
        if ref_date is None:
            row = conn.execute("SELECT MAX(latest_action_date) FROM contracts").fetchone()
            ref_date = row[0] if row and row[0] else datetime.now(timezone.utc).strftime("%Y-%m-%d")

        monthly = run_sql_file(conn, "01_spend_trends_monthly.sql")
        if not monthly.empty:
            monthly["month_label"] = monthly["fiscal_month"].map(format_month_label)
        else:
            monthly["month_label"] = pd.Series(dtype=str)
        fy = run_sql_file(conn, "02_spend_trends_fy.sql")
        category = run_sql_file(conn, "03_category_mix_psc.sql")
        suppliers = run_sql_file(conn, "04_supplier_concentration.sql")
        nearing = run_sql_file(
            conn,
            "05_contracts_nearing_end.sql",
            params={"ref_date": ref_date, "horizon_days": int(horizon_days)},
        )
        mods = run_sql_file(conn, "06_modifications_summary.sql")
        recon = run_sql_file(conn, "07_reconciliation_totals.sql")
        review_q = run_sql_file(conn, "09_anomaly_review_queue.sql")
        concentration = compute_hhi_and_concentration(suppliers)

        return {
            "ref_date": ref_date,
            "horizon_days": horizon_days,
            "monthly_trends": monthly,
            "fy_trends": fy,
            "category_mix": category,
            "supplier_concentration_df": suppliers,
            "supplier_concentration_metrics": concentration,
            "nearing_end": nearing,
            "modifications_summary": mods,
            "reconciliation_sql": recon,
            "review_queue": review_q,
        }
    finally:
        conn.close()


if __name__ == "__main__":
    s = run_anomaly_detection()
    print(json.dumps(s, indent=2))
