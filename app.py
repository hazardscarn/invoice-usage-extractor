import asyncio
import concurrent.futures
import os
import tempfile

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from dotenv import load_dotenv

load_dotenv()

from agent.agent import run_extraction

st.set_page_config(
    page_title="Utility Bill Extractor",
    page_icon="⚡",
    layout="wide",
)

# ── Async bridge ──────────────────────────────────────────────────────────────

def _run_async(coro):
    """Run an async coroutine safely from Streamlit's sync context."""
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


# ── Pipeline (cached per file) ────────────────────────────────────────────────

@st.cache_data(show_spinner=False)
def run_pipeline(file_bytes: bytes, filename: str):
    """Write PDF to a temp file and hand the path to the agent.
    The agent runs process_pdf_document → identify_usage_charts → extract_chart_data
    internally as tools; no pre-processing happens outside the agent."""
    with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as tmp:
        tmp.write(file_bytes)
        tmp_path = tmp.name
    try:
        return _run_async(run_extraction(tmp_path))
    finally:
        os.unlink(tmp_path)


# ── Chart rendering ───────────────────────────────────────────────────────────

def _chart_figure(chart) -> go.Figure:
    periods   = [dp.period for dp in chart.usage]
    values    = [dp.value  for dp in chart.usage]
    validated = [dp.validated for dp in chart.usage]

    fig = go.Figure()
    fig.add_trace(go.Bar(
        x=periods,
        y=values,
        name=chart.unit,
        marker_color=["#1976D2" if v else "#90CAF9" for v in validated],
        yaxis="y1",
        hovertemplate="%{x}<br>%{y} " + chart.unit + "<extra></extra>",
    ))

    layout_kwargs: dict = dict(
        yaxis=dict(title=chart.unit, gridcolor="#E0E0E0"),
        xaxis=dict(tickangle=-45),
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        margin=dict(t=40, b=10),
        height=320,
    )

    if chart.additional_series:
        series = chart.additional_series[0]
        fig.add_trace(go.Scatter(
            x=[dp.period for dp in series.data],
            y=[dp.value  for dp in series.data],
            name=f"{series.label} ({series.unit or ''})",
            line=dict(color="#FF7043", width=2),
            yaxis="y2",
            hovertemplate="%{x}<br>%{y}<extra></extra>",
        ))
        layout_kwargs["yaxis2"] = dict(
            title=series.unit or series.label,
            overlaying="y",
            side="right",
            gridcolor="rgba(0,0,0,0)",
        )

    fig.update_layout(**layout_kwargs)
    return fig


# ── Sidebar ───────────────────────────────────────────────────────────────────

with st.sidebar:
    st.header("⚡ Utility Bill Extractor")
    uploaded_file = st.file_uploader("Upload a utility bill PDF", type=["pdf"])
    st.caption("Residential and commercial utility bills supported.")
    if st.button("Clear cache", help="Force re-extraction on the current file"):
        st.cache_data.clear()
        st.rerun()

if not uploaded_file:
    st.title("Utility Bill Usage Extractor")
    st.info("Upload a utility bill PDF in the sidebar to get started.")
    st.stop()

# ── Run agent ─────────────────────────────────────────────────────────────────

with st.spinner(f"Running extraction agent on **{uploaded_file.name}** — this may take up to a minute…"):
    try:
        result, confirmed_charts = run_pipeline(uploaded_file.getvalue(), uploaded_file.name)
    except Exception as exc:
        st.error(f"Extraction failed: {exc}")
        st.stop()

# ── Bill summary ──────────────────────────────────────────────────────────────

st.title(f"📄 {uploaded_file.name}")

col1, col2, col3, col4 = st.columns(4)
col1.metric("Account Number", result.account_number or "—")
col2.metric("Billing Date",   result.billing_date   or "—")
col3.metric("Utility Types",  ", ".join(result.utility_types) if result.utility_types else "—")
col4.metric("Validation",     "✓ Passed" if result.validated else "⚠ Partial")

st.divider()

# ── Confirmed chart images ────────────────────────────────────────────────────

if confirmed_charts:
    st.subheader("Charts used for extraction")
    img_cols = st.columns(min(len(confirmed_charts), 4))
    for i, (col, img_bytes) in enumerate(zip(img_cols, confirmed_charts)):
        caption = result.charts[i].chart_title if i < len(result.charts) else f"Chart {i + 1}"
        col.image(img_bytes, caption=caption, use_container_width=True)
    st.divider()

# ── Per-chart data ────────────────────────────────────────────────────────────

st.subheader("Extracted Usage Data")

if not result.charts:
    st.warning("No usage data was extracted. Check the validation notes below.")
else:
    for chart in result.charts:
        st.markdown(f"#### {chart.chart_title}")

        tab_chart, tab_table = st.tabs(["Chart", "Data Table"])

        with tab_chart:
            if chart.usage:
                st.plotly_chart(_chart_figure(chart), use_container_width=True)
                st.caption(
                    "🔵 Dark blue = validated against bill text  "
                    "· Light blue = unvalidated  "
                    "· 🟠 Line = secondary series"
                )
            else:
                st.info("No primary consumption data extracted for this chart.")
                if chart.additional_series:
                    for series in chart.additional_series:
                        st.markdown(f"**{series.label}** ({series.unit or 'no unit'})")
                        s_rows = [{"Period": dp.period, "Value": dp.value} for dp in series.data]
                        st.dataframe(pd.DataFrame(s_rows), hide_index=True, use_container_width=True)

        with tab_table:
            if chart.usage:
                rows = [
                    {
                        "Period": dp.period,
                        f"Value ({chart.unit})": dp.value,
                        "Validated": "✓" if dp.validated else "?",
                    }
                    for dp in chart.usage
                ]
                st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)

            for series in chart.additional_series:
                with st.expander(f"Secondary: {series.label} ({series.unit or 'no unit'})"):
                    s_rows = [{"Period": dp.period, "Value": dp.value} for dp in series.data]
                    st.dataframe(pd.DataFrame(s_rows), hide_index=True, use_container_width=True)

        st.divider()

# ── Validation summary ────────────────────────────────────────────────────────

st.subheader("Validation Summary")

if result.validated:
    st.success("All primary usage data points validated against bill text.")
else:
    st.warning("Some usage data points could not be cross-validated with the bill text.")

if result.validation_notes:
    with st.expander("Validation notes", expanded=not result.validated):
        for note in result.validation_notes:
            st.markdown(f"- {note}")
