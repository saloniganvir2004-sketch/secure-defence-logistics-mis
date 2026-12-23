"""Stage 6: Secure Defence Logistics MIS — Streamlit Dashboard (localhost).

Guarantees implemented:
- Sidebar filters apply consistently to EVERY KPI, chart, table, and CSV export
  (including Needs Review counts/queue, supplier concentration/HHI, PSC mix,
  nearing end dates, and period spend).
- Anything that remains global (source-to-DB reconciliation, rejected/changes logs,
  30-row raw audit, system integrity & audit log) is explicitly labeled GLOBAL.
- Filtered Contracts shows the TRUE matching contract count and notes
  "showing first 1,000" whenever truncated.
- Single-month coverage automatically uses single-month labels (e.g. "September 2026 Spend")
  with zero trend claims; categorical month labels ("Sep 2026") on all axes.
- End-date results explicitly display "as of YYYY-MM-DD".
- Plain-English explanation of Net Obligations This Period, Cumulative Award Value,
  and why the naive sum is wrong.
- Failed logins NEVER record the typed username in the audit log.
- Admin lookup decryption is cached in session state per toggle-on so Streamlit
  reruns don't spam duplicate audit log entries.
- Streamlit Deploy button hidden via .streamlit/config.toml + defensive CSS.
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from config.settings import (
    ANOMALY_SUMMARY_PATH,
    AUDIT_LOG_PATH,
    AUTH_USERS_PATH,
    CHANGES_LOG_PATH,
    DB_PATH,
    EXCEL_REPORT_PATH,
    MANIFEST_PATH,
    PPTX_REPORT_PATH,
    RAW_SAMPLE_AUDIT_PATH,
    RECONCILIATION_PATH,
    REJECTED_LOG_PATH,
    ROLE_ADMIN,
    SECRETS_DIR,
    TABLEAU_CSV_PATH,
)
from src.analysis import format_month_label, get_filtered_analytics_bundle
from src.security import (
    append_audit_event,
    authenticate_user,
    load_encrypted_lookup,
    verify_audit_chain,
    verify_integrity_baseline,
    verify_raw_manifest_integrity,
)

st.set_page_config(
    page_title="Secure Defence Logistics MIS",
    page_icon="🛡️",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Clean executive styling + defensive hiding of the Streamlit Deploy button
st.markdown(
    """
    <style>
    [data-testid="stAppDeployButton"],
    .stDeployButton,
    button[kind="header"] span:has(> svg) {
        display: none !important;
        visibility: hidden !important;
    }
    .mis-banner {
        background: linear-gradient(90deg, #1B2A4A 0%, #334E68 100%);
        color: white;
        padding: 1rem 1.4rem;
        border-radius: 8px;
        margin-bottom: 1rem;
    }
    .mis-banner h2 { margin: 0; color: white; font-size: 1.55rem; }
    .mis-banner p { margin: 0.25rem 0 0 0; color: #D9E2EC; font-size: 0.9rem; }
    .disclaimer-box {
        background-color: #FFF8E6;
        border-left: 4px solid #C89B3C;
        padding: 0.65rem 0.9rem;
        border-radius: 4px;
        font-size: 0.88rem;
        margin-bottom: 0.8rem;
    }
    .explain-box {
        background-color: #F4F6F9;
        border-left: 4px solid #334E68;
        padding: 0.75rem 1rem;
        border-radius: 4px;
        font-size: 0.9rem;
        margin-top: 0.6rem;
        margin-bottom: 0.8rem;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


def _render_login() -> bool:
    """Render authentication gate; return True once authenticated."""
    if st.session_state.get("user"):
        return True

    st.markdown(
        """
        <div class="mis-banner">
            <h2>🛡️ Secure Defence Logistics MIS</h2>
            <p>Authenticated Local Analytical Console · USAspending.gov (Department of the Army) + Acquisition.gov PSC</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if not AUTH_USERS_PATH.exists():
        st.error(
            f"Authentication store not found outside repository (`{AUTH_USERS_PATH}`). "
            "Run `python -m src.security init-secrets` or `python refresh.py` first."
        )
        return False

    _, col_m, _ = st.columns([1, 1.3, 1])
    with col_m:
        st.subheader("Sign In")
        st.caption(
            f"Credentials are verified via bcrypt against the external store in `{SECRETS_DIR}` "
            "(never committed to git). Roles: **analyst** (pseudonymised) or **admin** (audit-logged unmasking)."
        )
        with st.form("login_form"):
            username = st.text_input("Username", placeholder="analyst or admin")
            password = st.text_input("Password", type="password")
            submitted = st.form_submit_button("Sign In", use_container_width=True)
        if submitted:
            try:
                user = authenticate_user(username, password)
            except Exception as exc:
                st.error(f"Authentication error: {exc}")
                return False
            if user:
                st.session_state["user"] = user
                st.session_state["unmask_suppliers"] = False
                st.session_state.pop("admin_lookup_cache", None)
                st.rerun()
            else:
                st.error("Invalid username or password. Failed attempt recorded (typed username redacted).")
    return False


def _apply_supplier_view(
    df: pd.DataFrame, lookup: dict[str, str] | None, col_name: str = "supplier_id"
) -> pd.DataFrame:
    out = df.copy()
    if lookup is not None and col_name in out.columns:
        out.insert(
            out.columns.get_loc(col_name) + 1,
            "supplier_name_admin_only",
            out[col_name].map(lambda sid: lookup.get(sid, "[UNMAPPED]")),
        )
    return out


def _load_filter_options() -> tuple[list[int], list[str], list[str]]:
    conn = sqlite3.connect(DB_PATH)
    try:
        fys = [r[0] for r in conn.execute("SELECT DISTINCT latest_fiscal_year FROM contracts ORDER BY latest_fiscal_year").fetchall()]
        cats = [r[0] for r in conn.execute("SELECT DISTINCT psc_category FROM contracts WHERE psc_category IS NOT NULL ORDER BY psc_category").fetchall()]
        types = [r[0] for r in conn.execute("SELECT DISTINCT award_type FROM contracts WHERE award_type IS NOT NULL ORDER BY award_type").fetchall()]
        return fys, cats, types
    finally:
        conn.close()


def _format_money(val: float) -> str:
    abs_v = abs(val)
    sign = "-" if val < 0 else ""
    if abs_v >= 1e9:
        return f"{sign}${abs_v/1e9:,.2f}B"
    if abs_v >= 1e6:
        return f"{sign}${abs_v/1e6:,.2f}M"
    return f"{sign}${abs_v:,.2f}"


def _active_filter_summary(sel_fy: str, sel_cat: str, sel_type: str, review_only: bool, min_val: float, horizon_days: int) -> str:
    parts = []
    if sel_fy != "All":
        parts.append(f"FY={sel_fy}")
    if sel_cat != "All":
        parts.append(f"PSC='{sel_cat}'")
    if sel_type != "All":
        parts.append(f"Type='{sel_type}'")
    if review_only:
        parts.append("Needs Review Only")
    if min_val > 0:
        parts.append(f"Min=${min_val:,.0f}")
    parts.append(f"End-Date Horizon≤{horizon_days}d")
    return " · ".join(parts) if len(parts) > 1 else f"All records · {parts[0]}"


def main() -> None:
    if not _render_login():
        return

    user = st.session_state["user"]
    is_admin = user["role"] == ROLE_ADMIN

    if not DB_PATH.exists():
        st.error(
            f"SQLite database not found at `{DB_PATH}`. "
            "Run `python refresh.py` to build the database from verified real data."
        )
        return

    try:
        recon = json.loads(RECONCILIATION_PATH.read_text(encoding="utf-8")) if RECONCILIATION_PATH.exists() else {}
        anomaly_global = json.loads(ANOMALY_SUMMARY_PATH.read_text(encoding="utf-8")) if ANOMALY_SUMMARY_PATH.exists() else {}
        manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8")) if MANIFEST_PATH.exists() else {}
    except Exception as exc:
        st.error(f"Failed reading pipeline metadata JSON files: {exc}")
        return

    periods = manifest.get("periods_covered", [])
    is_single_month = len(periods) == 1
    single_month_label = (
        format_month_label(periods[0]["start"][:7])
        if is_single_month
        else ""
    )
    period_display = (
        f"One month of coverage: {periods[0]['start']} to {periods[0]['end']} ({single_month_label})"
        if is_single_month
        else f"March and September, FY2024–FY2026 (sample months — {len(periods)}/6 verified: "
        + ", ".join(format_month_label(p["start"][:7]) for p in periods)
        + ")"
    )
    spend_tab_title = (
        f"📊 {single_month_label} Spend"
        if is_single_month
        else "📊 Sample Month Spend"
    )
    spend_long_name = (
        f"{pd.to_datetime(periods[0]['start']).strftime('%B %Y')} Spend"
        if is_single_month
        else "Sample-Month Spend (March & September, FY2024–FY2026)"
    )

    # Sidebar — User, Role Controls & Filters
    with st.sidebar:
        st.markdown(f"### 👤 {user['display_name']}")
        st.caption(f"User: `{user['username']}` | Role: **{user['role'].upper()}**")
        if st.button("Sign Out", use_container_width=True):
            append_audit_event(actor=user["username"], role=user["role"], action="logout", details={})
            st.session_state.clear()
            st.rerun()

        st.divider()
        st.markdown("#### Confidentiality Control")
        lookup_map: dict[str, str] | None = None
        if is_admin:
            prev_unmask = bool(st.session_state.get("unmask_suppliers", False))
            unmask = st.toggle(
                "Unmask Supplier Names (Admin)",
                value=prev_unmask,
                help="Decrypts external Fernet lookup in memory once per toggle-on and logs the event.",
            )
            st.session_state["unmask_suppliers"] = unmask
            if unmask:
                cached = st.session_state.get("admin_lookup_cache")
                if cached is None:
                    try:
                        # Log once on transition to unmasked state
                        cached = load_encrypted_lookup(role=user["role"], username=user["username"], log_access=True)
                        st.session_state["admin_lookup_cache"] = cached
                    except Exception as exc:
                        st.error(f"Lookup decrypt failed: {exc}")
                        st.session_state["unmask_suppliers"] = False
                        cached = None
                lookup_map = cached
                if lookup_map is not None:
                    st.warning("Unmasked view active (Admin only, logged once on unlock).")
            else:
                if prev_unmask:
                    append_audit_event(actor=user["username"], role=user["role"], action="lookup_remasked", details={})
                st.session_state.pop("admin_lookup_cache", None)
                st.info("Suppliers masked with HMAC-SHA256 pseudonyms.")
        else:
            st.info("Analyst role: supplier names are locked to keyed pseudonyms.")

        st.divider()
        st.markdown("#### Filters (apply to KPIs, charts, tables & exports)")
        try:
            fy_opts, cat_opts, type_opts = _load_filter_options()
        except Exception as exc:
            st.error(f"Error loading filter options: {exc}")
            return

        sel_fy = st.selectbox("Fiscal Year (latest action)", ["All"] + [str(y) for y in fy_opts])
        sel_cat = st.selectbox("PSC Category", ["All"] + cat_opts)
        sel_type = st.selectbox("Award Type", ["All"] + type_opts)
        horizon_days = st.select_slider("Nearing End Date Horizon (days)", options=[30, 60, 90, 180], value=90)
        review_only = st.checkbox("Only 'needs review' contracts", value=False)
        min_val = st.number_input("Min Net Obligation (USD)", min_value=0.0, value=0.0, step=100000.0)

    # Banner
    st.markdown(
        f"""
        <div class="mis-banner">
            <h2>🛡️ Secure Defence Logistics MIS</h2>
            <p>Real Public Data: USAspending.gov (Department of the Army) + Acquisition.gov PSC April 2025 · {period_display}</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    try:
        bundle = get_filtered_analytics_bundle(
            fiscal_year=None if sel_fy == "All" else int(sel_fy),
            psc_category=None if sel_cat == "All" else sel_cat,
            award_type=None if sel_type == "All" else sel_type,
            review_only=review_only,
            min_value=None if min_val <= 0 else float(min_val),
            horizon_days=int(horizon_days),
            limit_rows=1000,
        )
    except Exception as exc:
        st.error(f"Database query error: {exc}")
        return

    kpis = bundle["kpis"]
    true_count = bundle["true_match_count"]
    ref_date = bundle["ref_date"]
    active_filter_txt = _active_filter_summary(sel_fy, sel_cat, sel_type, review_only, min_val, horizon_days)
    st.caption(f"**Active filter scope:** {active_filter_txt} · **End-date reference:** as of `{ref_date}`")

    # Filtered KPI Row (ALL reflect active sidebar filters!)
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Unique Contracts (Filtered)", f"{int(kpis.get('contract_count', 0)):,}")
    c2.metric("Net Obligations This Period", _format_money(float(kpis.get("net_obligations_this_period_usd", 0.0))))
    c3.metric("PSC Match Rate", f"{float(kpis.get('psc_match_rate_pct', 0.0)):.1f}%")
    c4.metric(f"Ending ≤ {horizon_days}d (as of {ref_date})", f"{len(bundle['nearing_end']):,}")
    c5.metric("Flagged 'Needs Review'", f"{int(kpis.get('total_needs_review', 0)):,}")

    tabs = st.tabs([
        spend_tab_title,
        "📦 Categories & Suppliers",
        "📋 Filtered Contracts",
        "⏳ Nearing End Date",
        "🔍 Needs Review Queue",
        "⚖️ Reconciliation (GLOBAL)",
        "🔐 Security & Audit (GLOBAL)",
    ])

    # ---- Tab 1: Spend (single month OR multi-month dynamically!) ----
    with tabs[0]:
        st.subheader(spend_long_name)
        if is_single_month:
            st.info(
                f"Coverage is currently **one complete month** ({periods[0]['start']} to {periods[0]['end']}). "
                "Multi-month/year-over-year trend claims are intentionally omitted until additional months are ingested."
            )
        else:
            st.info(
                f"**Sample-month coverage only:** March and September, FY2024–FY2026 ({len(periods)} of 6 verified months). "
                "This is **not** a continuous 3-full-year time series — do not read gaps between bars as continuous trends."
            )

        m_df = bundle["monthly_spend"]
        if m_df.empty or true_count == 0:
            st.warning("No transactions match the active filters. Adjust or clear sidebar filters to view spend.")
        else:
            col_a, col_b = st.columns([1.4, 1])
            with col_a:
                fig = px.bar(
                    m_df,
                    x="month_label",
                    y="net_obligations_usd",
                    color=m_df["fiscal_year"].astype(str),
                    text=m_df["net_obligations_usd"].map(_format_money),
                    title=(
                        f"{single_month_label} Net Obligations (Filtered, USD)"
                        if is_single_month
                        else "Monthly Net Obligations (Filtered, USD)"
                    ),
                    labels={"month_label": "Month", "net_obligations_usd": "Net Obligations (USD)", "color": "FY"},
                )
                fig.update_xaxes(type="category")
                fig.update_traces(textposition="outside")
                fig.update_layout(height=400, uniformtext_minsize=8, uniformtext_mode="hide")
                st.plotly_chart(fig, use_container_width=True)
            with col_b:
                st.subheader("Month Breakdown (Filtered)")
                show_m = m_df[["month_label", "fiscal_year", "active_contracts", "transaction_count", "net_obligations_usd", "positive_obligations_usd", "deobligations_usd"]]
                st.dataframe(show_m, use_container_width=True, hide_index=True)

            st.subheader("Plain-English Guide: Why Modifications Cannot Be Summed Naively")
            net_period = float(kpis.get("net_obligations_this_period_usd", 0.0))
            cum_dedup = float(kpis.get("cumulative_award_value_deduped_usd", 0.0))
            naive_sum = float(kpis.get("naive_double_counted_cumulative_usd", 0.0))
            overcount = naive_sum - cum_dedup

            mc1, mc2, mc3 = st.columns(3)
            mc1.metric("1. Net Obligations This Period", _format_money(net_period))
            mc2.metric("2. Cumulative Award Value (Deduped)", _format_money(cum_dedup))
            mc3.metric("3. Naive Sum (WRONG — Double-Counted)", _format_money(naive_sum))

            st.markdown(
                f"""
                <div class="explain-box">
                <strong>In plain words (for the currently filtered {int(kpis.get('contract_count', 0)):,} contracts):</strong>
                <ul>
                  <li><strong>Net obligations this period ({_format_money(net_period)}):</strong> How much money was newly committed minus cancelled (<em>deobligated</em>) during the downloaded month(s). Calculated by summing the per-action change (<code>federal_action_obligation</code>).</li>
                  <li><strong>Cumulative award value ({_format_money(cum_dedup)}):</strong> Each contract's lifetime obligated total <em>so far</em>, including earlier months outside this download. Taken once per contract from its <strong>latest</strong> transaction (<code>total_dollars_obligated</code>).</li>
                  <li><strong>Why the naive sum ({_format_money(naive_sum)}) is wrong:</strong> USAspending repeats the contract's full lifetime total on <em>every</em> modification row. Adding that column across rows counts the same money over and over — overstating these contracts by <strong>{_format_money(overcount)}</strong>!</li>
                </ul>
                </div>
                """,
                unsafe_allow_html=True,
            )

    # ---- Tab 2: Categories & Suppliers (Filtered!) ----
    with tabs[1]:
        cat_df = bundle["category_mix"]
        sup_all = bundle["supplier_concentration_df"]
        conc = bundle["supplier_concentration_metrics"]
        if true_count == 0 or cat_df.empty:
            st.warning("No category or supplier records match the active filters.")
        else:
            col1, col2 = st.columns(2)
            with col1:
                top_cats = cat_df.head(12).sort_values("net_obligations_usd", ascending=True)
                fig_c = px.bar(
                    top_cats,
                    x="net_obligations_usd",
                    y="psc_category",
                    orientation="h",
                    title="Top PSC Categories (Filtered, Official Acquisition.gov Join)",
                    labels={"net_obligations_usd": "Net Obligations (USD)", "psc_category": "PSC Category"},
                )
                fig_c.update_layout(height=440)
                st.plotly_chart(fig_c, use_container_width=True)
            with col2:
                st.subheader("Supplier Concentration (Filtered)")
                cc1, cc2, cc3 = st.columns(3)
                cc1.metric("HHI", f"{conc.get('hhi', 0):,.1f}")
                cc2.metric("CR5 (%)", f"{conc.get('cr5_pct', 0):.2f}%")
                cc3.metric("CR10 (%)", f"{conc.get('cr10_pct', 0):.2f}%")
                st.caption(
                    f"Market structure on filtered set: **{conc.get('interpretation', 'N/A')}** "
                    f"({conc.get('positive_supplier_count', 0):,} suppliers with positive net obligations)."
                )
                if sup_all.empty:
                    st.info("No suppliers with non-zero net obligations in this filter selection.")
                else:
                    sup_df = _apply_supplier_view(sup_all.head(20), lookup_map)
                    st.dataframe(sup_df, use_container_width=True, hide_index=True)

            # Filtered supplier CSV export
            if not sup_all.empty:
                st.download_button(
                    "Download Filtered Supplier Summary (CSV)",
                    data=sup_all.to_csv(index=False).encode("utf-8"),
                    file_name="filtered_suppliers_pseudonymised.csv",
                    mime="text/csv",
                    help="Always exports pseudonymised supplier_id only (no plaintext supplier names).",
                )

    # ---- Tab 3: Filtered Contracts (TRUE match count!) ----
    with tabs[2]:
        filtered_df = bundle["filtered_contracts"]
        shown_n = len(filtered_df)
        if true_count > shown_n:
            st.subheader(f"Filtered Contracts — {true_count:,} match (showing first {shown_n:,})")
        else:
            st.subheader(f"Filtered Contracts — {true_count:,} match (showing all {shown_n:,})")

        if filtered_df.empty:
            st.warning("No contracts match the current filters. Try clearing one or more sidebar filters.")
        else:
            disp_df = _apply_supplier_view(filtered_df, lookup_map)
            st.dataframe(disp_df, use_container_width=True, hide_index=True)
            st.download_button(
                (
                    f"Download Filtered Contracts CSV (first {shown_n:,} of {true_count:,})"
                    if true_count > shown_n
                    else f"Download Filtered Contracts CSV (all {shown_n:,})"
                ),
                data=filtered_df.to_csv(index=False).encode("utf-8"),
                file_name="filtered_army_contracts_pseudonymised.csv",
                mime="text/csv",
                help="Always exports pseudonymised supplier_id only (never plaintext admin names).",
            )

    # ---- Tab 4: Nearing End Date (Filtered + explicit as-of date!) ----
    with tabs[3]:
        ne_df = bundle["nearing_end"]
        st.subheader(f"Contracts Ending Within {horizon_days} Days — as of {ref_date} (Filtered)")
        if ne_df.empty:
            st.info(f"No filtered contracts end within {horizon_days} days as of {ref_date}.")
        else:
            st.metric(f"Count Nearing End Date (as of {ref_date})", f"{len(ne_df):,}")
            st.dataframe(_apply_supplier_view(ne_df, lookup_map), use_container_width=True, hide_index=True)
            st.download_button(
                f"Download Nearing-End-Date CSV ({len(ne_df):,} rows)",
                data=ne_df.to_csv(index=False).encode("utf-8"),
                file_name=f"contracts_ending_{horizon_days}d_as_of_{ref_date}.csv",
                mime="text/csv",
            )

    # ---- Tab 5: Needs Review Queue (Filtered!) ----
    with tabs[4]:
        st.markdown(
            '<div class="disclaimer-box"><strong>Important:</strong> Flags indicate <strong>"needs review"</strong> based on '
            'statistical extremity or transparent rule thresholds ONLY. This dataset contains NO ground-truth fraud labels. '
            '<strong>Never interpret a flag as fraud.</strong></div>',
            unsafe_allow_html=True,
        )
        rc1, rc2, rc3, rc4 = st.columns(4)
        rc1.metric("Isolation Forest (Filtered)", f"{int(kpis.get('iso_forest_flagged', 0)):,}")
        rc2.metric("Rule Baseline (Filtered)", f"{int(kpis.get('rule_flagged', 0)):,}")
        rc3.metric("Both Methods (Filtered)", f"{int(kpis.get('both_flagged', 0)):,}")
        rc4.metric("Jaccard Overlap (Filtered)", f"{float(kpis.get('jaccard_overlap', 0.0)):.3f}")

        rq = bundle["review_queue"]
        if rq.empty:
            st.info("No 'needs review' contracts match the current filters.")
        else:
            method_filter = st.radio(
                "Filter by detector",
                ["All", "both", "isolation_forest", "rule_baseline"],
                horizontal=True,
            )
            rq_view = rq if method_filter == "All" else rq[rq["flagged_by"] == method_filter]
            if rq_view.empty:
                st.warning("No flagged contracts match that detector filter.")
            else:
                st.caption(f"Showing {len(rq_view):,} flagged contracts matching active sidebar filters + detector.")
                st.dataframe(_apply_supplier_view(rq_view, lookup_map), use_container_width=True, hide_index=True)
                st.download_button(
                    f"Download Needs-Review Queue CSV ({len(rq_view):,} rows)",
                    data=rq_view.to_csv(index=False).encode("utf-8"),
                    file_name="needs_review_queue_pseudonymised.csv",
                    mime="text/csv",
                )

    # ---- Tab 6: Reconciliation & Quality (Explicitly GLOBAL) ----
    with tabs[5]:
        st.info("**GLOBAL VIEW (Unfiltered):** Source-to-SQLite reconciliation, rejection logs, and the 30-row raw-source audit always cover the full ingested dataset regardless of sidebar filters.")
        r1, r2, r3, r4 = st.columns(4)
        r1.metric("Raw Rows (Global)", f"{recon.get('raw_contract_rows', 0):,}")
        r2.metric("Clean TX Rows (Global)", f"{recon.get('clean_transaction_rows', 0):,}")
        r3.metric("Rejected Rows (Global)", f"{recon.get('rejected_rows', 0):,}")
        r4.metric("Unexplained Diff (USD)", f"${recon.get('diff_explained_by_rejections_usd', 0):.2f}")

        dc = recon.get("double_counting_check", {})
        st.markdown(
            f"""
            <div class="explain-box">
            <strong>Raw-to-DB Double-Counting Check (GLOBAL):</strong><br/>
            • Raw CSV sum of <code>total_dollars_obligated</code>: <strong>${dc.get('raw_naive_sum_total_dollars_obligated_usd', 0):,.2f}</strong><br/>
            • SQLite sum of <code>total_dollars_obligated</code>: <strong>${dc.get('naive_sum_total_dollars_obligated_usd', 0):,.2f}</strong> (diff = ${dc.get('raw_vs_db_naive_sum_diff_usd', 0):,.2f})<br/>
            • Deduplicated latest cumulative snapshot: <strong>${dc.get('deduped_latest_cumulative_obligated_usd', 0):,.2f}</strong><br/>
            • Double-counting avoided: <strong>${dc.get('avoided_double_count_usd', 0):,.2f}</strong>
            </div>
            """,
            unsafe_allow_html=True,
        )

        st.json(recon)
        if RAW_SAMPLE_AUDIT_PATH.exists():
            st.subheader("30 Random Records: Raw Source vs. Cleaned DB (GLOBAL)")
            st.dataframe(pd.read_csv(RAW_SAMPLE_AUDIT_PATH), use_container_width=True, hide_index=True)

        if REJECTED_LOG_PATH.exists():
            rej_df = pd.read_csv(REJECTED_LOG_PATH)
            st.subheader(f"Rejected / Deduplicated Rows Log ({len(rej_df):,} rows)")
            if rej_df.empty:
                st.success("Zero rows rejected.")
            else:
                st.dataframe(rej_df.head(200), use_container_width=True, hide_index=True)

        if CHANGES_LOG_PATH.exists():
            chg_df = pd.read_csv(CHANGES_LOG_PATH)
            st.subheader(f"Field Changes Log ({len(chg_df):,} changes logged)")
            if chg_df.empty:
                st.success("Zero field rewrites required on this source slice.")
            else:
                st.dataframe(chg_df.head(200), use_container_width=True, hide_index=True)

        st.subheader("Generated Reports Status")
        for label, path in [
            ("Excel MIS Report", EXCEL_REPORT_PATH),
            ("5-Slide Management Deck (PPTX)", PPTX_REPORT_PATH),
            ("Tableau Public CSV", TABLEAU_CSV_PATH),
        ]:
            if path.exists():
                st.write(f"✅ **{label}**: `{path.name}` ({path.stat().st_size:,} bytes)")
            else:
                st.write(f"⚠️ **{label}**: Not generated yet.")

    # ---- Tab 7: Security & Audit (Explicitly GLOBAL) ----
    with tabs[6]:
        st.info("**GLOBAL VIEW (Unfiltered):** File integrity checks and the hash-chained audit log always reflect system-wide state regardless of sidebar filters.")
        ok_raw, err_raw, n_raw = verify_raw_manifest_integrity()
        ok_base, err_base, n_base = verify_integrity_baseline()
        ok_aud, err_aud, n_aud = verify_audit_chain()

        ic1, ic2, ic3 = st.columns(3)
        ic1.metric("Raw Manifest SHA-256", "PASS" if ok_raw else "FAIL", f"{n_raw} files")
        ic2.metric("DB & SQL Baseline", "PASS" if ok_base else "FAIL", f"{n_base} files")
        ic3.metric("Audit Hash Chain", "PASS" if ok_aud else "FAIL", f"{n_aud} events")

        if not ok_raw:
            st.error(f"Raw integrity issues: {err_raw}")
        if not ok_base:
            st.error(f"Baseline integrity issues: {err_base}")
        if not ok_aud:
            st.error(f"Audit chain tampering detected: {err_aud}")

        st.caption(
            "Security controls are demonstration-grade local controls verified by automated tests; "
            "they are not a substitute for enterprise IAM, HSM, TLS, or formal security accreditation."
        )

        if is_admin:
            st.subheader("Hash-Chained Audit Log (Admin Only)")
            if AUDIT_LOG_PATH.exists():
                events = [json.loads(ln) for ln in AUDIT_LOG_PATH.read_text(encoding="utf-8").splitlines() if ln.strip()]
                st.dataframe(pd.DataFrame(events).tail(100), use_container_width=True, hide_index=True)
            else:
                st.info("Audit log is empty.")
        else:
            st.info("Full audit event details are restricted to the **admin** role.")


if __name__ == "__main__":
    main()
