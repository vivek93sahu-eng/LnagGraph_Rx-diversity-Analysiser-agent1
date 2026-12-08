"""Streamlit front end for the LangGraph Rx Diversity analyser notebook.

The notebook's RTWP processing function is a placeholder/pass-through. This app
keeps that behaviour explicit: it prepares, validates, analyses and exports the
three-column trend CSV, but it does not perform antenna mapping or RTWP
calculation that is not implemented in the source notebook.
"""

from __future__ import annotations

import io
import os
import re
import zipfile
from typing import TypedDict

import matplotlib

matplotlib.use("Agg")  # Non-interactive backend for Streamlit/server deployments.
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import streamlit as st
from langgraph.graph import END, StateGraph


REQUIRED_COLUMNS = ["Period start time", "LNCEL Name", "Rx diversity"]


class TelecomState(TypedDict, total=False):
    """State passed between LangGraph workflow nodes."""

    input_bytes: bytes
    input_filename: str
    use_ai_summary: bool
    openai_api_key: str
    raw_df: pd.DataFrame
    rtwp_df: pd.DataFrame
    validated_df: pd.DataFrame
    pivots: dict[str, pd.DataFrame]
    charts: dict[str, bytes]
    summary: str
    summary_stats: dict[str, float | int]
    output_file: bytes
    rejected_records: int


def read_input_csv(csv_bytes: bytes) -> pd.DataFrame:
    """Read an uploaded CSV file into a DataFrame."""
    if not csv_bytes:
        raise ValueError("The uploaded CSV file is empty.")

    try:
        dataframe = pd.read_csv(io.BytesIO(csv_bytes))
    except UnicodeDecodeError as exc:
        raise ValueError(
            "The CSV encoding could not be read. Save the file as UTF-8 CSV and upload it again."
        ) from exc
    except pd.errors.EmptyDataError as exc:
        raise ValueError("The uploaded file does not contain a readable CSV table.") from exc

    if dataframe.empty:
        raise ValueError("The uploaded CSV contains headers but no data rows.")

    missing = [column for column in REQUIRED_COLUMNS if column not in dataframe.columns]
    if missing:
        raise ValueError(
            "Required column(s) missing: "
            + ", ".join(missing)
            + ". Expected columns: "
            + ", ".join(REQUIRED_COLUMNS)
        )

    return dataframe


def load_csv_node(state: TelecomState) -> dict:
    """LangGraph node: load the uploaded CSV."""
    return {"raw_df": read_input_csv(state["input_bytes"])}


def process_rtwp_data(raw_df: pd.DataFrame) -> pd.DataFrame:
    """Notebook-compatible RTWP stage.

    The source notebook explicitly labels this function as a local placeholder
    and returns the input DataFrame unchanged. Replace this function with the
    real RTWP/antenna processor when that implementation is available.
    """
    return raw_df.copy()


def process_rtwp_node(state: TelecomState) -> dict:
    """LangGraph node: run the RTWP processing stage."""
    return {"rtwp_df": process_rtwp_data(state["raw_df"])}


def prepare_analysis_node(state: TelecomState) -> dict:
    """Map source columns to the standard trend-analyser column names."""
    dataframe = state["rtwp_df"]
    prepared = pd.DataFrame(index=dataframe.index)

    prepared["_timestamp"] = pd.to_datetime(
        dataframe["Period start time"], errors="coerce"
    )
    prepared["_carrier"] = (
        dataframe["LNCEL Name"].fillna("").astype(str).str.strip()
    )
    prepared["_diversity"] = pd.to_numeric(
        dataframe["Rx diversity"], errors="coerce"
    )
    prepared["_source_index"] = dataframe.index

    return {"validated_df": prepared}


def validate_measurements(dataframe: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """Apply the notebook's non-negative diversity rule plus safe null checks.

    Invalid timestamps, empty carrier names, non-numeric values, infinite
    values, and negative diversity values are excluded from trend analysis.
    """
    validated = dataframe.copy()
    numeric_values = validated["_diversity"].to_numpy(dtype=float, na_value=np.nan)
    finite_values = np.isfinite(numeric_values)

    keep_mask = (
        validated["_timestamp"].notna()
        & validated["_carrier"].ne("")
        & validated["_diversity"].notna()
        & pd.Series(finite_values, index=validated.index)
        & validated["_diversity"].ge(0)
    )

    clean = validated.loc[keep_mask].copy()
    rejected = int(len(validated) - len(clean))
    if clean.empty:
        raise ValueError(
            "No valid records remain after validation. Check timestamps, carrier names, "
            "and non-negative numeric Rx diversity values."
        )

    return clean.sort_values(["_carrier", "_timestamp"]), rejected


def validate_node(state: TelecomState) -> dict:
    """LangGraph node: validate and count excluded records."""
    validated, rejected = validate_measurements(state["validated_df"])
    return {"validated_df": validated, "rejected_records": rejected}


def pivot_node(state: TelecomState) -> dict:
    """Build one timestamp/average-diversity pivot for each carrier."""
    dataframe = state["validated_df"]
    pivots: dict[str, pd.DataFrame] = {}

    for carrier in sorted(dataframe["_carrier"].dropna().unique().tolist()):
        carrier_data = dataframe.loc[dataframe["_carrier"] == carrier]
        pivot = carrier_data.pivot_table(
            index="_timestamp", values="_diversity", aggfunc="mean"
        ).sort_index()
        pivots[str(carrier)] = pivot

    if not pivots:
        raise ValueError("No carrier-level trend data could be generated.")

    return {"pivots": pivots}


def create_png_chart(
    pivot: pd.DataFrame, carrier: str, checkpoint_label: str = "All"
) -> bytes:
    """Render a carrier's Rx Diversity trend as a PNG image in memory."""
    figure, axis = plt.subplots(figsize=(10, 4.8))
    try:
        if not pivot.empty:
            axis.plot(
                pivot.index,
                pivot.iloc[:, 0],
                marker="o",
                linewidth=1.8,
                label=carrier,
            )

        axis.set_title(f"RX Diversity Trend - {carrier} ({checkpoint_label})")
        axis.set_xlabel("Timestamp")
        axis.set_ylabel("Average RX Diversity")
        axis.grid(True, alpha=0.3)
        axis.legend(loc="best")
        figure.autofmt_xdate()
        figure.tight_layout()

        image_buffer = io.BytesIO()
        figure.savefig(image_buffer, format="png", dpi=150, bbox_inches="tight")
        return image_buffer.getvalue()
    finally:
        plt.close(figure)


def chart_node(state: TelecomState) -> dict:
    """LangGraph node: generate one chart image for every carrier."""
    charts = {
        carrier: create_png_chart(pivot, carrier, "All")
        for carrier, pivot in state["pivots"].items()
    }
    return {"charts": charts}


def _excel_sheet_name(value: str, used_names: set[str]) -> str:
    """Create a valid, unique Excel worksheet name (maximum 31 characters)."""
    cleaned = re.sub(r"[\\/*?:\[\]]", "_", str(value)).strip("' ") or "Carrier"
    base = cleaned[:31]
    candidate = base
    suffix_number = 2
    while candidate.casefold() in used_names:
        suffix = f"_{suffix_number}"
        candidate = f"{base[: 31 - len(suffix)]}{suffix}"
        suffix_number += 1
    used_names.add(candidate.casefold())
    return candidate


def build_summary_stats(state: TelecomState) -> dict[str, float | int]:
    """Calculate deterministic statistics from the validated measurements."""
    values = state["validated_df"]["_diversity"].astype(float)
    return {
        "input_records": int(len(state["raw_df"])),
        "analysed_records": int(len(state["validated_df"])),
        "rejected_records": int(state.get("rejected_records", 0)),
        "carrier_count": int(state["validated_df"]["_carrier"].nunique()),
        "average_rx_diversity": float(values.mean()),
        "maximum_rx_diversity": float(values.max()),
        "minimum_rx_diversity": float(values.min()),
    }


def _format_fallback_summary(stats: dict[str, float | int]) -> str:
    """Create the no-API-key summary used by the notebook's fallback path."""
    return (
        "### Telecom RX Diversity Analysis Report\n\n"
        f"- **Total input records:** {stats['input_records']:,}\n"
        f"- **Records analysed:** {stats['analysed_records']:,}\n"
        f"- **Records excluded during validation:** {stats['rejected_records']:,}\n"
        f"- **Carriers analysed:** {stats['carrier_count']:,}\n"
        f"- **Average RX diversity:** {stats['average_rx_diversity']:.4f}\n"
        f"- **Maximum RX diversity:** {stats['maximum_rx_diversity']:.4f}\n"
        f"- **Minimum RX diversity:** {stats['minimum_rx_diversity']:.4f}\n"
    )


def summary_node(state: TelecomState) -> dict:
    """LangGraph node: produce a local summary and optionally an AI summary."""
    stats = build_summary_stats(state)
    fallback_summary = _format_fallback_summary(stats)

    if not state.get("use_ai_summary"):
        return {"summary": fallback_summary, "summary_stats": stats}

    api_key = state.get("openai_api_key") or os.environ.get("OPENAI_API_KEY")
    if not api_key:
        return {
            "summary": (
                f"{fallback_summary}\n*AI summary was skipped because no OpenAI API key was provided.*"
            ),
            "summary_stats": stats,
        }

    try:
        from langchain_openai import ChatOpenAI

        model = ChatOpenAI(
            model="gpt-4o-mini",
            api_key=api_key,
            temperature=0.2,
        )
        prompt = (
            "Summarize this Rx Diversity analysis using only the supplied metrics. "
            "Do not infer causes or network conditions not represented by the data.\n\n"
            f"{fallback_summary}"
        )
        response = model.invoke(prompt)
        ai_text = getattr(response, "content", str(response))
        return {
            "summary": f"{fallback_summary}\n### AI-assisted observations\n\n{ai_text}",
            "summary_stats": stats,
        }
    except Exception as exc:
        return {
            "summary": (
                f"{fallback_summary}\n"
                f"*AI summary was unavailable; the local metrics summary is shown instead. ({type(exc).__name__})*"
            ),
            "summary_stats": stats,
        }


def write_output_workbook(state: TelecomState) -> bytes:
    """Write source data, validated trends, pivots and summary to an Excel file."""
    output = io.BytesIO()
    stats = state.get("summary_stats") or build_summary_stats(state)

    summary_frame = pd.DataFrame(
        [{"Metric": key.replace("_", " ").title(), "Value": value} for key, value in stats.items()]
    )

    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        state["rtwp_df"].to_excel(writer, sheet_name="Original Data", index=False)
        state["validated_df"].to_excel(writer, sheet_name="Filtered Trends", index=False)
        summary_frame.to_excel(writer, sheet_name="Analysis Summary", index=False)

        used_names = {"original data", "filtered trends", "analysis summary"}
        for carrier, pivot in state["pivots"].items():
            sheet_name = _excel_sheet_name(f"Pivot - {carrier}", used_names)
            pivot.reset_index().to_excel(writer, sheet_name=sheet_name, index=False)

    output.seek(0)
    return output.getvalue()


def export_node(state: TelecomState) -> dict:
    """LangGraph node: export the analysis workbook."""
    return {"output_file": write_output_workbook(state)}


def build_graph():
    """Build and compile the notebook's sequential LangGraph pipeline."""
    builder = StateGraph(TelecomState)
    builder.add_node("load_csv", load_csv_node)
    builder.add_node("process_rtwp", process_rtwp_node)
    builder.add_node("prepare_analysis", prepare_analysis_node)
    builder.add_node("validate", validate_node)
    builder.add_node("pivot", pivot_node)
    builder.add_node("chart", chart_node)
    builder.add_node("export", export_node)
    builder.add_node("summary", summary_node)

    builder.set_entry_point("load_csv")
    builder.add_edge("load_csv", "process_rtwp")
    builder.add_edge("process_rtwp", "prepare_analysis")
    builder.add_edge("prepare_analysis", "validate")
    builder.add_edge("validate", "pivot")
    builder.add_edge("pivot", "chart")
    builder.add_edge("chart", "export")
    builder.add_edge("export", "summary")
    builder.add_edge("summary", END)
    return builder.compile()


def create_chart_zip(charts: dict[str, bytes]) -> bytes:
    """Package generated carrier chart PNGs into a downloadable ZIP archive."""
    archive_buffer = io.BytesIO()
    with zipfile.ZipFile(archive_buffer, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
        for carrier, image_bytes in charts.items():
            safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", carrier).strip("._") or "carrier"
            archive.writestr(f"chart_{safe_name}.png", image_bytes)
    archive_buffer.seek(0)
    return archive_buffer.getvalue()


def render_results(result: TelecomState, source_filename: str) -> None:
    """Render the completed analysis and its download actions."""
    stats = result["summary_stats"]
    st.success("Rx Diversity analysis completed.")

    metric_columns = st.columns(4)
    metric_columns[0].metric("Input records", f"{stats['input_records']:,}")
    metric_columns[1].metric("Analysed records", f"{stats['analysed_records']:,}")
    metric_columns[2].metric("Carriers", f"{stats['carrier_count']:,}")
    metric_columns[3].metric("Excluded records", f"{stats['rejected_records']:,}")

    st.subheader("Analysis summary")
    st.markdown(result["summary"])

    st.subheader("Carrier trend charts")
    chart_items = list(result["charts"].items())
    for start in range(0, len(chart_items), 2):
        columns = st.columns(2)
        for column, (carrier, image_bytes) in zip(columns, chart_items[start : start + 2]):
            with column:
                st.image(image_bytes, caption=f"RX Diversity Trend - {carrier}", use_container_width=True)

    st.subheader("Validated trend data")
    st.dataframe(result["validated_df"], use_container_width=True, hide_index=True)

    workbook_name = f"{os.path.splitext(source_filename)[0]}_rx_diversity_report.xlsx"
    st.download_button(
        label="Download Excel report",
        data=result["output_file"],
        file_name=workbook_name,
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        type="primary",
    )
    st.download_button(
        label="Download all charts (ZIP)",
        data=create_chart_zip(result["charts"]),
        file_name="rx_diversity_charts.zip",
        mime="application/zip",
    )


# ------------------------------- Streamlit UI -------------------------------

st.set_page_config(
    page_title="Rx Diversity Trend Analyser",
    page_icon="📶",
    layout="wide",
)

st.title("📶 Rx Diversity Trend Analyser")
st.caption("CSV-based trend analysis powered by a LangGraph workflow")
st.info(
    "The notebook's RTWP processing step is currently a pass-through placeholder. "
    "This app analyses the Rx Diversity values already present in the uploaded CSV; "
    "it does not perform RTWP antenna mapping or diversity calculations."
)

with st.sidebar:
    st.header("Input and options")
    uploaded_file = st.file_uploader(
        "Upload network report CSV",
        type=["csv"],
        help="The file must contain Period start time, LNCEL Name, and Rx diversity columns.",
    )

    st.markdown("**Required CSV columns**")
    for column_name in REQUIRED_COLUMNS:
        st.code(column_name, language=None)

    use_ai_summary = st.checkbox("Generate an AI-assisted summary", value=False)
    api_key = ""
    if use_ai_summary:
        api_key = st.text_input(
            "OpenAI API key",
            type="password",
            value=os.environ.get("OPENAI_API_KEY", ""),
            help="Used only to generate the optional summary. The key is not written to the report.",
        )

    run_analysis = st.button(
        "Run Rx Diversity Analysis",
        type="primary",
        use_container_width=True,
        disabled=uploaded_file is None,
    )

if run_analysis and uploaded_file is not None:
    initial_state: TelecomState = {
        "input_bytes": uploaded_file.getvalue(),
        "input_filename": uploaded_file.name,
        "use_ai_summary": use_ai_summary,
        "openai_api_key": api_key,
    }
    try:
        with st.spinner("Running the LangGraph analysis pipeline..."):
            graph = build_graph()
            analysis_result = graph.invoke(initial_state)
        # Do not retain the uploaded file bytes or API key in the UI session result.
        analysis_result.pop("input_bytes", None)
        analysis_result.pop("openai_api_key", None)
        st.session_state["rx_diversity_result"] = analysis_result
        st.session_state["rx_diversity_filename"] = uploaded_file.name
    except Exception as error:
        st.error(f"Analysis failed: {error}")
        st.session_state.pop("rx_diversity_result", None)
        st.session_state.pop("rx_diversity_filename", None)

if "rx_diversity_result" in st.session_state:
    render_results(
        st.session_state["rx_diversity_result"],
        st.session_state.get("rx_diversity_filename", "network_report.csv"),
    )
elif uploaded_file is None:
    st.markdown(
        "Upload a CSV file from the sidebar, then select **Run Rx Diversity Analysis**."
    )
