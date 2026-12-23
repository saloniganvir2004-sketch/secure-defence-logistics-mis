"""Stage 7: Automated MIS Exports.

Generates (all using pseudonymised supplier_id — NO plaintext supplier names):
1. Excel MIS Report (.xlsx) with multiple formatted sheets, reconciliation, KPIs,
   plain-English double-counting guide, categorical month labels, and embedded charts.
2. 5-Slide Management Presentation (.pptx) with crisp matplotlib charts and
   real verified figures. Automatically omits trend claims when only 1 month is covered.
3. Tableau Public-ready clean CSV (outputs/army_contracts_tableau_ready.csv).
"""
from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
from pathlib import Path
from typing import Any

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import openpyxl
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
import pandas as pd
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Inches, Pt

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config.settings import (
    ANOMALY_SUMMARY_PATH,
    DB_PATH,
    EXCEL_REPORT_PATH,
    MANIFEST_PATH,
    PPTX_REPORT_PATH,
    RECONCILIATION_PATH,
    TABLEAU_CSV_PATH,
    ensure_dirs,
)
from src.analysis import format_month_label, get_full_analytics_bundle

NAVY_HEX = "1B2A4A"
SLATE_HEX = "334E68"
ACCENT_HEX = "C89B3C"
LIGHT_BG_HEX = "F4F6F9"
NAVY_RGB = RGBColor(0x1B, 0x2A, 0x4A)
SLATE_RGB = RGBColor(0x33, 0x4E, 0x68)
ACCENT_RGB = RGBColor(0xC8, 0x9B, 0x3C)
WHITE_RGB = RGBColor(0xFF, 0xFF, 0xFF)
MUTED_RGB = RGBColor(0x52, 0x60, 0x6D)


def _style_sheet_table(ws, header_fill: PatternFill, header_font: Font) -> None:
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[1].height = 28

    for col_idx in range(1, ws.max_column + 1):
        col_letter = get_column_letter(col_idx)
        max_len = 0
        for row_idx in range(1, min(ws.max_row + 1, 200)):
            val = ws.cell(row=row_idx, column=col_idx).value
            if val is not None:
                max_len = max(max_len, len(str(val)))
        ws.column_dimensions[col_letter].width = min(max(max_len + 3, 12), 42)


def _df_to_sheet(wb: openpyxl.Workbook, title: str, df: pd.DataFrame, header_fill: PatternFill, header_font: Font):
    ws = wb.create_sheet(title=title[:31])
    ws.append(list(df.columns))
    for row in df.itertuples(index=False, name=None):
        ws.append([None if pd.isna(v) else v for v in row])
    _style_sheet_table(ws, header_fill, header_font)
    for col_idx, col_name in enumerate(df.columns, start=1):
        low = col_name.lower()
        fmt = None
        if any(k in low for k in ["usd", "obligat", "ceiling", "value", "deoblig"]):
            fmt = "$#,##0.00"
        elif "pct" in low or "share" in low:
            fmt = "0.00"
        if fmt:
            for r in range(2, ws.max_row + 1):
                if isinstance(ws.cell(r, col_idx).value, (int, float)):
                    ws.cell(r, col_idx).number_format = fmt
    return ws


def _coverage_info(bundle: dict[str, Any], manifest: dict[str, Any]) -> dict[str, Any]:
    periods = manifest.get("periods_covered", [])
    is_single = len(periods) == 1
    if is_single:
        short_lbl = format_month_label(periods[0]["start"][:7])
        long_lbl = pd.to_datetime(periods[0]["start"]).strftime("%B %Y")
        period_str = f"One month of coverage: {periods[0]['start']} to {periods[0]['end']} ({short_lbl})"
        spend_title = f"{long_lbl} Spend"
        spend_sheet = f"{short_lbl} Spend"
    else:
        short_lbl = f"{len(periods)}/6 sample months"
        long_lbl = "Sample-Month"
        months_list = ", ".join(format_month_label(p["start"][:7]) for p in periods)
        period_str = f"March and September, FY2024–FY2026 (sample months — {len(periods)}/6 verified: {months_list})"
        spend_title = "Sample-Month Spend (No Continuous Trend Claim)"
        spend_sheet = "Sample Month Spend"
    return {
        "is_single": is_single,
        "short_lbl": short_lbl,
        "long_lbl": long_lbl,
        "period_str": period_str,
        "spend_title": spend_title,
        "spend_sheet": spend_sheet,
    }


def generate_excel_report(bundle: dict[str, Any], recon: dict[str, Any], anomaly: dict[str, Any]) -> Path:
    ensure_dirs()
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8")) if MANIFEST_PATH.exists() else {}
    cov = _coverage_info(bundle, manifest)
    dc = recon.get("double_counting_check", {})

    wb = openpyxl.Workbook()
    header_fill = PatternFill(start_color=NAVY_HEX, end_color=NAVY_HEX, fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True, size=10)
    kpi_fill = PatternFill(start_color=LIGHT_BG_HEX, end_color=LIGHT_BG_HEX, fill_type="solid")

    # Sheet 1: Executive Summary
    ws = wb.active
    ws.title = "Executive Summary"
    ws.merge_cells("A1:D1")
    ws["A1"] = "SECURE DEFENCE LOGISTICS MIS — EXECUTIVE SUMMARY"
    ws["A1"].font = Font(color="FFFFFF", bold=True, size=14)
    ws["A1"].fill = header_fill
    ws["A1"].alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[1].height = 34

    ws.merge_cells("A2:D2")
    ws["A2"] = f"Real Public Data: USAspending.gov (Department of the Army) + Acquisition.gov PSC April 2025 | {cov['period_str']} | Suppliers Pseudonymised"
    ws["A2"].font = Font(italic=True, size=9, color="334E68")
    ws.row_dimensions[2].height = 20

    conc = bundle["supplier_concentration_metrics"]
    summary_rows = [
        ("Section", "Metric", "Value", "Plain-English Meaning / Notes"),
        ("Coverage", "Periods covered", cov["short_lbl"], cov["period_str"]),
        ("Source Records", "Raw contract transaction rows", recon.get("raw_contract_rows", 0), "Verified by SHA-256"),
        ("Source Records", "Clean deduplicated transactions", recon.get("clean_transaction_rows", 0), "Keyed on contract_transaction_unique_key"),
        ("Source Records", "Rejected / duplicate rows logged", recon.get("rejected_rows", 0), "See rejected_rows.csv"),
        ("Source Records", "Unique contracts", recon.get("unique_contracts", 0), "Keyed on contract_award_unique_key"),
        ("Source Records", "Unique suppliers (pseudonymised)", recon.get("unique_suppliers_pseudonymised", 0), "HMAC-SHA256, key outside repo"),
        ("Reference Join", "PSC reference codes loaded", recon.get("psc_unique_codes_loaded", 0), "Acquisition.gov PSC April 2025"),
        ("Reference Join", "PSC match rate (%)", recon.get("psc_match_rate_pct", 0), "Transactions matched to official PSC"),
        ("Financial Totals", "Net obligations this period (USD)", recon.get("db_tx_obligation_sum_usd", 0), "New obligations minus cancellations in covered month(s)"),
        ("Financial Totals", "Cumulative award value, deduped (USD)", dc.get("deduped_latest_cumulative_obligated_usd", 0), "Lifetime obligated total per contract (latest row only)"),
        ("Financial Totals", "Naive sum (WRONG, double-counted USD)", dc.get("naive_sum_total_dollars_obligated_usd", 0), "Summing repeated lifetime totals across modifications"),
        ("Financial Totals", "Double-counting avoided (USD)", dc.get("avoided_double_count_usd", 0), "Naive sum minus deduplicated cumulative total"),
        ("Reconciliation", "Raw vs DB unexplained diff (USD)", recon.get("diff_explained_by_rejections_usd", 0), "Exact check (target: 0.00)"),
        ("Reconciliation", "Raw vs DB naive sum diff (USD)", dc.get("raw_vs_db_naive_sum_diff_usd", 0), "Exact check (target: 0.00)"),
        ("Concentration", "HHI (positive spend suppliers)", conc.get("hhi", 0), conc.get("interpretation", "")),
        ("Concentration", "Top 5 supplier share (%)", conc.get("cr5_pct", 0), "CR5"),
        ("Concentration", "Top 10 supplier share (%)", conc.get("cr10_pct", 0), "CR10"),
        ("Lifecycle", f"Contracts ending ≤ {bundle['horizon_days']}d (as of {bundle['ref_date']})", int(len(bundle["nearing_end"])), f"Reference date: as of {bundle['ref_date']}"),
        ("Review Flags", "Total flagged 'needs review'", anomaly.get("comparison", {}).get("total_needs_review", 0), "Needs review ONLY — never fraud"),
        ("Review Flags", "Isolation Forest flagged", anomaly.get("isolation_forest", {}).get("flagged_count", 0), f"Contamination={anomaly.get('isolation_forest', {}).get('contamination')}"),
        ("Review Flags", "Rule baseline flagged", anomaly.get("rule_baseline", {}).get("flagged_count", 0), "Transparent rule thresholds"),
        ("Review Flags", "Flagged by both methods", anomaly.get("comparison", {}).get("flagged_by_both", 0), f"Jaccard={anomaly.get('comparison', {}).get('jaccard_overlap', 0)}"),
    ]
    start_row = 4
    for offset, vals in enumerate(summary_rows):
        r = start_row + offset
        for c, v in enumerate(vals, start=1):
            cell = ws.cell(row=r, column=c, value=v)
            if offset == 0:
                cell.fill = PatternFill(start_color=SLATE_HEX, end_color=SLATE_HEX, fill_type="solid")
                cell.font = header_font
            elif offset % 2 == 0:
                cell.fill = kpi_fill
            if c == 3 and isinstance(v, (int, float)) and "USD" in str(vals[1]):
                cell.number_format = "$#,##0.00"
    for col_idx, width in [(1, 20), (2, 42), (3, 22), (4, 52)]:
        ws.column_dimensions[get_column_letter(col_idx)].width = width

    # Sheet 2: Monthly Spend (categorical label!)
    m_df = bundle["monthly_trends"].copy()
    if "month_label" in m_df.columns:
        cols_order = ["month_label"] + [c for c in m_df.columns if c not in {"month_label", "fiscal_month"}]
        m_df = m_df[cols_order]
    ws_m = _df_to_sheet(wb, cov["spend_sheet"], m_df, header_fill, header_font)
    if len(m_df) > 0:
        chart = BarChart()
        chart.title = f"{cov['spend_title']} — Net Obligations (USD)"
        chart.y_axis.title = "USD"
        chart.x_axis.title = "Month"
        net_col_idx = list(m_df.columns).index("net_obligations_usd") + 1
        data_ref = Reference(ws_m, min_col=net_col_idx, min_row=1, max_row=ws_m.max_row)
        cats_ref = Reference(ws_m, min_col=1, min_row=2, max_row=ws_m.max_row)
        chart.add_data(data_ref, titles_from_data=True)
        chart.set_categories(cats_ref)
        chart.legend = None
        chart.width = 18
        chart.height = 10
        ws_m.add_chart(chart, "I2")

    # Sheet 3: FY Summary (sample months only)
    fy_df = bundle["fy_trends"].copy()
    if "fiscal_year" in fy_df.columns:
        fy_df["scope_note"] = "Sample months only (not full fiscal year)"
    _df_to_sheet(wb, "FY Sample Summary", fy_df, header_fill, header_font)

    # Sheet 4: Category Mix (PSC) + Chart
    ws_c = _df_to_sheet(wb, "Category Mix PSC", bundle["category_mix"], header_fill, header_font)
    if len(bundle["category_mix"]) > 0:
        max_cat_row = min(ws_c.max_row, 11)
        chart2 = BarChart()
        chart2.type = "bar"
        chart2.title = "Top 10 PSC Categories by Net Obligations (USD)"
        data_ref = Reference(ws_c, min_col=5, min_row=1, max_row=max_cat_row)
        cats_ref = Reference(ws_c, min_col=1, min_row=2, max_row=max_cat_row)
        chart2.add_data(data_ref, titles_from_data=True)
        chart2.set_categories(cats_ref)
        chart2.legend = None
        chart2.width = 20
        chart2.height = 12
        ws_c.add_chart(chart2, "H2")

    # Sheet 5: Top 100 Suppliers (pseudonymised)
    _df_to_sheet(wb, "Top Suppliers", bundle["supplier_concentration_df"].head(100), header_fill, header_font)

    # Sheet 6: Nearing End Date (labeled as-of)
    _df_to_sheet(wb, f"EndDate as of {bundle['ref_date']}"[:31], bundle["nearing_end"].head(500), header_fill, header_font)

    # Sheet 7: Needs Review Queue
    _df_to_sheet(wb, "Needs Review Queue", bundle["review_queue"].head(500), header_fill, header_font)

    # Sheet 8: Reconciliation & Double-Count Check
    recon_rows = [
        ("Raw Contract Rows", recon.get("raw_contract_rows")),
        ("Clean Transaction Rows", recon.get("clean_transaction_rows")),
        ("Rejected Rows", recon.get("rejected_rows")),
        ("Duplicate TX Keys Removed", recon.get("duplicate_tx_keys_removed")),
        ("Row Count Check Diff (should be 0)", recon.get("row_count_check_diff")),
        ("Raw Net Obligations Sum (USD)", recon.get("raw_obligation_sum_usd")),
        ("Rejected Obligation Sum (USD)", recon.get("rejected_obligation_sum_usd")),
        ("DB TX Net Obligations Sum (USD)", recon.get("db_tx_obligation_sum_usd")),
        ("DB Contracts Net Obligations Sum (USD)", recon.get("db_contracts_obligation_sum_usd")),
        ("Raw vs DB TX Diff (USD)", recon.get("diff_raw_vs_db_tx_usd")),
        ("Explained After Rejections Diff (USD)", recon.get("diff_explained_by_rejections_usd")),
        ("TX vs Contracts Rollup Diff (USD)", recon.get("diff_tx_vs_contracts_usd")),
        ("Raw Naive Cumulative Sum (USD)", dc.get("raw_naive_sum_total_dollars_obligated_usd")),
        ("DB Naive Cumulative Sum (USD)", dc.get("naive_sum_total_dollars_obligated_usd")),
        ("Raw vs DB Naive Sum Diff (USD)", dc.get("raw_vs_db_naive_sum_diff_usd")),
        ("Deduped Latest Cumulative Award Value (USD)", dc.get("deduped_latest_cumulative_obligated_usd")),
        ("Avoided Double-Counting (USD)", dc.get("avoided_double_count_usd")),
    ]
    _df_to_sheet(wb, "Reconciliation", pd.DataFrame(recon_rows, columns=["Check", "Value"]), header_fill, header_font)

    wb.save(EXCEL_REPORT_PATH)
    return EXCEL_REPORT_PATH


def generate_tableau_csv(db_path: Path | None = None) -> Path:
    ensure_dirs()
    conn = sqlite3.connect(db_path or DB_PATH)
    try:
        df = pd.read_sql_query(
            """
            SELECT
                c.contract_award_unique_key,
                c.award_id_piid,
                c.supplier_id,
                c.recipient_state,
                c.recipient_country,
                c.awarding_office_name,
                c.psc_code,
                c.psc_name,
                c.psc_category,
                c.psc_level2_category,
                c.naics_code,
                c.award_type,
                c.contract_pricing_type,
                c.extent_competed,
                c.first_action_date,
                c.latest_action_date,
                c.latest_fiscal_year,
                c.pop_start_date,
                c.pop_current_end_date,
                c.transaction_count,
                c.modification_count,
                c.deobligation_tx_count,
                ROUND(c.total_obligated_value, 2) AS net_obligations_period_usd,
                ROUND(c.latest_cumulative_obligated, 2) AS cumulative_award_value_deduped_usd,
                ROUND(c.latest_ceiling_value, 2) AS latest_ceiling_usd,
                c.has_psc_match,
                COALESCE(r.review_status, 'normal') AS review_status,
                COALESCE(r.iso_forest_flag, 0) AS iso_forest_flag,
                COALESCE(r.rule_flag, 0) AS rule_flag,
                COALESCE(r.iso_forest_score, 0.0) AS iso_forest_score,
                COALESCE(r.flagged_by, 'none') AS flagged_by,
                COALESCE(r.review_reasons, '') AS review_reasons
            FROM contracts c
            LEFT JOIN review_flags r
                ON c.contract_award_unique_key = r.contract_award_unique_key
            ORDER BY c.total_obligated_value DESC
            """,
            conn,
        )
    finally:
        conn.close()
    df.to_csv(TABLEAU_CSV_PATH, index=False, encoding="utf-8")
    return TABLEAU_CSV_PATH


def _add_slide_header(slide, title: str, subtitle: str = "") -> None:
    bar = slide.shapes.add_shape(1, Inches(0), Inches(0), Inches(13.333), Inches(1.05))
    bar.fill.solid()
    bar.fill.fore_color.rgb = NAVY_RGB
    bar.line.fill.background()

    tf = slide.shapes.add_textbox(Inches(0.6), Inches(0.18), Inches(12.0), Inches(0.55)).text_frame
    p = tf.paragraphs[0]
    p.text = title
    p.font.size = Pt(24)
    p.font.bold = True
    p.font.color.rgb = WHITE_RGB

    if subtitle:
        sf = slide.shapes.add_textbox(Inches(0.6), Inches(0.68), Inches(12.0), Inches(0.3)).text_frame
        sp = sf.paragraphs[0]
        sp.text = subtitle
        sp.font.size = Pt(11)
        sp.font.color.rgb = RGBColor(0xD9, 0xE2, 0xEC)


def _add_footer(slide, page_num: int) -> None:
    tf = slide.shapes.add_textbox(Inches(0.6), Inches(7.05), Inches(12.1), Inches(0.35)).text_frame
    p = tf.paragraphs[0]
    p.text = f"Secure Defence Logistics MIS  |  Public USAspending.gov + Acquisition.gov PSC Data (Pseudonymised)  |  Slide {page_num}/5"
    p.font.size = Pt(9)
    p.font.color.rgb = MUTED_RGB


def generate_pptx_deck(bundle: dict[str, Any], recon: dict[str, Any], anomaly: dict[str, Any]) -> Path:
    ensure_dirs()
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]

    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8")) if MANIFEST_PATH.exists() else {}
    cov = _coverage_info(bundle, manifest)
    dc = recon.get("double_counting_check", {})

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)

        # Chart 1: Categorical month labels ("Sep 2026", etc.)
        ch_monthly = tmp / "monthly.png"
        m_df = bundle["monthly_trends"]
        x_labels = list(m_df["month_label"]) if "month_label" in m_df.columns else [format_month_label(x) for x in m_df["fiscal_month"]]
        fig, ax = plt.subplots(figsize=(7.2, 4.0), dpi=160)
        bars = ax.bar(range(len(x_labels)), m_df["net_obligations_usd"] / 1e9, color="#1B2A4A", width=0.55)
        ax.set_xticks(range(len(x_labels)))
        ax.set_xticklabels(x_labels, rotation=0 if len(x_labels) <= 4 else 25, fontsize=10)
        ax.set_title(
            f"{cov['spend_title']} — Net Obligations ($ Billions)",
            fontsize=12, fontweight="bold", color="#1B2A4A",
        )
        ax.set_ylabel("USD Billions")
        ax.grid(axis="y", linestyle="--", alpha=0.35)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        for b in bars:
            h = b.get_height()
            ax.text(b.get_x() + b.get_width() / 2, h, f"${h:.2f}B", ha="center", va="bottom", fontsize=9, fontweight="bold")
        plt.tight_layout()
        fig.savefig(ch_monthly, bbox_inches="tight", facecolor="white")
        plt.close(fig)

        # Chart 2: Top 8 PSC Categories
        ch_cat = tmp / "categories.png"
        c_df = bundle["category_mix"].head(8).sort_values("net_obligations_usd", ascending=True)
        fig, ax = plt.subplots(figsize=(7.4, 4.2), dpi=160)
        ax.barh(c_df["psc_category"].str.slice(0, 32), c_df["net_obligations_usd"] / 1e9, color="#334E68")
        ax.set_title("Top PSC Categories by Net Obligations ($ Billions)", fontsize=12, fontweight="bold", color="#1B2A4A")
        ax.set_xlabel("USD Billions")
        ax.grid(axis="x", linestyle="--", alpha=0.35)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        plt.tight_layout()
        fig.savefig(ch_cat, bbox_inches="tight", facecolor="white")
        plt.close(fig)

        # Chart 3: Anomaly Method Comparison
        ch_anom = tmp / "anomaly.png"
        comp = anomaly.get("comparison", {})
        labels = ["Both Methods", "Isolation Forest\nOnly", "Rule Baseline\nOnly"]
        vals = [comp.get("flagged_by_both", 0), comp.get("isolation_forest_only", 0), comp.get("rule_baseline_only", 0)]
        fig, ax = plt.subplots(figsize=(6.0, 3.8), dpi=160)
        bars = ax.bar(labels, vals, color=["#C89B3C", "#1B2A4A", "#486581"])
        ax.set_title("Contracts Flagged 'Needs Review' by Method", fontsize=12, fontweight="bold", color="#1B2A4A")
        ax.set_ylabel("Number of Contracts")
        ax.grid(axis="y", linestyle="--", alpha=0.35)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        for b in bars:
            h = int(b.get_height())
            ax.text(b.get_x() + b.get_width() / 2, h, f"{h:,}", ha="center", va="bottom", fontsize=10, fontweight="bold")
        plt.tight_layout()
        fig.savefig(ch_anom, bbox_inches="tight", facecolor="white")
        plt.close(fig)

        # ---- Slide 1: Title & Scope ----
        s1 = prs.slides.add_slide(blank)
        bg = s1.shapes.add_shape(1, Inches(0), Inches(0), Inches(13.333), Inches(7.5))
        bg.fill.solid()
        bg.fill.fore_color.rgb = NAVY_RGB
        bg.line.fill.background()

        accent = s1.shapes.add_shape(1, Inches(0.8), Inches(2.2), Inches(1.4), Inches(0.08))
        accent.fill.solid()
        accent.fill.fore_color.rgb = ACCENT_RGB
        accent.line.fill.background()

        t1 = s1.shapes.add_textbox(Inches(0.8), Inches(2.45), Inches(11.5), Inches(1.2)).text_frame
        p = t1.paragraphs[0]
        p.text = "Secure Defence Logistics MIS"
        p.font.size = Pt(42)
        p.font.bold = True
        p.font.color.rgb = WHITE_RGB

        t2 = s1.shapes.add_textbox(Inches(0.8), Inches(3.55), Inches(11.2), Inches(1.0)).text_frame
        p2 = t2.paragraphs[0]
        p2.text = "Reconciled Procurement Analytics, Anomaly Screening & Confidentiality Controls\nUSAspending.gov (Department of the Army) + Acquisition.gov PSC Reference"
        p2.font.size = Pt(18)
        p2.font.color.rgb = RGBColor(0xD9, 0xE2, 0xEC)

        t3 = s1.shapes.add_textbox(Inches(0.8), Inches(5.3), Inches(11.5), Inches(1.2)).text_frame
        p3 = t3.paragraphs[0]
        p3.text = (
            f"{cov['period_str']}\n"
            f"Raw Rows: {recon.get('raw_contract_rows', 0):,}  |  Unique Contracts: {recon.get('unique_contracts', 0):,}  |  "
            f"Net Obligations: ${recon.get('db_tx_obligation_sum_usd', 0)/1e9:.2f}B\n"
            "No synthetic data. No classified or Indian defence data. Supplier names pseudonymised."
        )
        p3.font.size = Pt(13)
        p3.font.color.rgb = RGBColor(0xBC, 0xCA, 0xDC)

        # ---- Slide 2: Period Spend & Double-Counting Guard ----
        s2 = prs.slides.add_slide(blank)
        _add_slide_header(
            s2,
            f"1. {cov['spend_title']} & Modification Integrity",
            "Plain-English distinction between period spend, cumulative award value, and double-counted naive sums",
        )
        s2.shapes.add_picture(str(ch_monthly), Inches(0.55), Inches(1.4), width=Inches(7.5))

        box = s2.shapes.add_textbox(Inches(8.35), Inches(1.45), Inches(4.5), Inches(5.2)).text_frame
        box.word_wrap = True
        bullets = [
            ("Three Dollar Figures Explained", True, 15, NAVY_RGB),
            (f"• Net obligations this period (${recon.get('db_tx_obligation_sum_usd', 0)/1e9:.2f}B): new money committed minus cancellations in the covered month(s).", False, 11.5, SLATE_RGB),
            (f"• Cumulative award value (${dc.get('deduped_latest_cumulative_obligated_usd', 0)/1e9:.2f}B): each contract's lifetime total so far, taken once from its latest row.", False, 11.5, SLATE_RGB),
            (f"• Naive sum (${dc.get('naive_sum_total_dollars_obligated_usd', 0)/1e9:.2f}B — WRONG): adding a repeated lifetime total across modification rows overstates spend by ${dc.get('avoided_double_count_usd', 0)/1e9:.2f}B.", False, 11.5, SLATE_RGB),
            (f"• Raw vs DB diff (after {recon.get('rejected_rows', 0)} rejections): ${recon.get('diff_explained_by_rejections_usd', 0):.2f}.", False, 11.5, SLATE_RGB),
            (f"• Raw vs DB naive sum diff: ${dc.get('raw_vs_db_naive_sum_diff_usd', 0):.2f}.", False, 11.5, SLATE_RGB),
        ]
        for i, (txt, bold, size, col) in enumerate(bullets):
            para = box.paragraphs[0] if i == 0 else box.add_paragraph()
            para.text = txt
            para.font.bold = bold
            para.font.size = Pt(size)
            para.font.color.rgb = col
            para.space_after = Pt(11)
        _add_footer(s2, 2)

        # ---- Slide 3: Category Mix & Supplier Concentration ----
        s3 = prs.slides.add_slide(blank)
        _add_slide_header(
            s3,
            "2. PSC Category Mix & Supplier Concentration",
            "Official Acquisition.gov PSC April 2025 join + HHI/CR concentration on pseudonymised suppliers",
        )
        s3.shapes.add_picture(str(ch_cat), Inches(0.55), Inches(1.4), width=Inches(7.7))

        conc = bundle["supplier_concentration_metrics"]
        box3 = s3.shapes.add_textbox(Inches(8.5), Inches(1.5), Inches(4.3), Inches(4.8)).text_frame
        box3.word_wrap = True
        b3 = [
            ("Concentration & Coverage", True, 16, NAVY_RGB),
            (f"• PSC match rate: {recon.get('psc_match_rate_pct', 0):.2f}% matched official GSA codes.", False, 12, SLATE_RGB),
            (f"• Unique suppliers (pseudonymised): {recon.get('unique_suppliers_pseudonymised', 0):,}.", False, 12, SLATE_RGB),
            (f"• Top 5 supplier share (CR5): {conc.get('cr5_pct', 0):.2f}%.", False, 12, SLATE_RGB),
            (f"• Top 10 supplier share (CR10): {conc.get('cr10_pct', 0):.2f}%.", False, 12, SLATE_RGB),
            (f"• HHI: {conc.get('hhi', 0):,.1f} — {conc.get('interpretation', '')}.", False, 12, SLATE_RGB),
            (f"• Contracts ending ≤ {bundle['horizon_days']}d as of {bundle['ref_date']}: {len(bundle['nearing_end']):,}.", False, 12, SLATE_RGB),
        ]
        for i, (txt, bold, size, col) in enumerate(b3):
            para = box3.paragraphs[0] if i == 0 else box3.add_paragraph()
            para.text = txt
            para.font.bold = bold
            para.font.size = Pt(size)
            para.font.color.rgb = col
            para.space_after = Pt(12)
        _add_footer(s3, 3)

        # ---- Slide 4: Needs-Review Screening ----
        s4 = prs.slides.add_slide(blank)
        _add_slide_header(
            s4,
            "3. Anomaly Screening: Isolation Forest vs. Rule Baseline",
            "Flags indicate 'needs review' for human analyst triage — NEVER fraud determinations",
        )
        s4.shapes.add_picture(str(ch_anom), Inches(0.6), Inches(1.55), width=Inches(6.6))

        box4 = s4.shapes.add_textbox(Inches(7.6), Inches(1.55), Inches(5.1), Inches(4.8)).text_frame
        box4.word_wrap = True
        b4 = [
            ("Method Comparison", True, 16, NAVY_RGB),
            (f"• Contracts scored: {anomaly.get('total_contracts_scored', 0):,}.", False, 12, SLATE_RGB),
            (f"• Isolation Forest (2% contamination): {anomaly.get('isolation_forest', {}).get('flagged_count', 0):,} flagged.", False, 12, SLATE_RGB),
            (f"• Rule baseline (p99 value, ≥10 mods, >110% ceiling, |z|≥3.5, large deob): {anomaly.get('rule_baseline', {}).get('flagged_count', 0):,} flagged.", False, 12, SLATE_RGB),
            (f"• Overlap (both methods): {comp.get('flagged_by_both', 0):,} (Jaccard={comp.get('jaccard_overlap', 0):.3f}).", False, 12, SLATE_RGB),
            ("Why both?", True, 13, NAVY_RGB),
            ("• Rules catch known policy thresholds cleanly.\n• Isolation Forest surfaces unusual multi-metric combinations.\n• Every flagged row stores plain-English reason data.", False, 12, SLATE_RGB),
        ]
        for i, (txt, bold, size, col) in enumerate(b4):
            para = box4.paragraphs[0] if i == 0 else box4.add_paragraph()
            para.text = txt
            para.font.bold = bold
            para.font.size = Pt(size)
            para.font.color.rgb = col
            para.space_after = Pt(10)
        _add_footer(s4, 4)

        # ---- Slide 5: Security Controls, Limits & Next Steps ----
        s5 = prs.slides.add_slide(blank)
        _add_slide_header(
            s5,
            "4. Security Controls, Verification Limits & Next Steps",
            "What is verified by automated tests — and what remains out of scope for a local prototype",
        )
        left_tf = s5.shapes.add_textbox(Inches(0.65), Inches(1.45), Inches(5.8), Inches(5.2)).text_frame
        left_tf.word_wrap = True
        left_items = [
            ("Implemented & Tested Controls", True, 16, NAVY_RGB),
            ("• Keyed HMAC-SHA256 supplier pseudonyms (key outside repo).", False, 13, SLATE_RGB),
            ("• Fernet-encrypted lookup file, decryptable only by admin role.", False, 13, SLATE_RGB),
            ("• bcrypt hashed passwords & Admin/Analyst RBAC.", False, 13, SLATE_RGB),
            ("• Failed logins NEVER record the typed username.", False, 13, SLATE_RGB),
            ("• Parameterised SQL queries across all .sql files.", False, 13, SLATE_RGB),
            ("• SHA-256 hash-chained audit log + raw/DB integrity checks.", False, 13, SLATE_RGB),
        ]
        for i, (txt, bold, size, col) in enumerate(left_items):
            para = left_tf.paragraphs[0] if i == 0 else left_tf.add_paragraph()
            para.text = txt
            para.font.bold = bold
            para.font.size = Pt(size)
            para.font.color.rgb = col
            para.space_after = Pt(12)

        right_tf = s5.shapes.add_textbox(Inches(6.9), Inches(1.45), Inches(5.8), Inches(5.2)).text_frame
        right_tf.word_wrap = True
        right_items = [
            ("Honest Limitations & Next Steps", True, 16, NAVY_RGB),
            (f"• Coverage: {cov['period_str']}.", False, 13, SLATE_RGB),
            ("• Raw USAspending CSVs on local disk contain public recipient names for audit.", False, 13, SLATE_RGB),
            ("• No ground-truth fraud labels exist — anomaly model cannot measure precision/recall vs. fraud.", False, 13, SLATE_RGB),
            ("• Local prototype auth/keys need enterprise SSO, HSM, TLS, and accreditation for production.", False, 13, SLATE_RGB),
            ("• German ministry rows verified as authentic USAspending host-nation facility closeout records.", False, 13, SLATE_RGB),
        ]
        for i, (txt, bold, size, col) in enumerate(right_items):
            para = right_tf.paragraphs[0] if i == 0 else right_tf.add_paragraph()
            para.text = txt
            para.font.bold = bold
            para.font.size = Pt(size)
            para.font.color.rgb = col
            para.space_after = Pt(12)
        _add_footer(s5, 5)

    prs.save(PPTX_REPORT_PATH)
    return PPTX_REPORT_PATH


def run_all_exports() -> dict[str, str]:
    bundle = get_full_analytics_bundle()
    recon = json.loads(RECONCILIATION_PATH.read_text(encoding="utf-8"))
    anomaly = json.loads(ANOMALY_SUMMARY_PATH.read_text(encoding="utf-8"))

    xlsx = generate_excel_report(bundle, recon, anomaly)
    pptx = generate_pptx_deck(bundle, recon, anomaly)
    tcsv = generate_tableau_csv()
    return {
        "excel_report": str(xlsx),
        "pptx_deck": str(pptx),
        "tableau_csv": str(tcsv),
    }


if __name__ == "__main__":
    out = run_all_exports()
    print(json.dumps(out, indent=2))
