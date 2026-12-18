"""Interactive Streamlit dashboard consuming the AssetGuard AI FastAPI backend."""

from __future__ import annotations

import os
from typing import Any

import httpx
import pandas as pd
import streamlit as st

DEFAULT_API_URL = os.getenv("ASSETGUARD_API_URL", "http://127.0.0.1:8000")

st.set_page_config(
    page_title="AssetGuard AI | Auditoría Industrial y Consulta Documental",
    layout="wide",
)


def _inject_clean_styles() -> None:
    """Apply subtle tabular-number typography and bordered KPI cards."""
    st.markdown(
        """
        <style>
          [data-testid="stMetric"] {
            background-color: #FFFFFF;
            border: 1px solid #E5E7EB;
            border-radius: 10px;
            padding: 14px 16px;
          }
          [data-testid="stMetricLabel"] {
            color: #6E6E73;
          }
          [data-testid="stMetricValue"],
          [data-testid="stDataFrame"] {
            font-variant-numeric: tabular-nums;
          }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _api_get(base_url: str, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Perform a GET request against the FastAPI service and return parsed JSON."""
    url = f"{base_url.rstrip('/')}{path}"
    with httpx.Client(timeout=10.0) as client:
        response = client.get(url, params=params)
        response.raise_for_status()
        return dict(response.json())


def _render_audit_tab(api_url: str) -> None:
    """Render deterministic CAPEX/OPEX reconciliation KPIs and filterable asset table."""
    summary = _api_get(api_url, "/audit/summary")

    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Total Solicitado (USD)", f"${summary['total_requested_usd']:,.2f}")
    col2.metric("Aprobado ACTIVE (USD)", f"${summary['approved_active_usd']:,.2f}")
    col3.metric("Observado / Excluido (USD)", f"${summary['flagged_or_excluded_usd']:,.2f}")
    col4.metric("Activos sin Especificaciones ERP", f"{summary['missing_master_specs_rows']} filas")

    st.divider()

    buckets_df = pd.DataFrame(summary["buckets"])
    if not buckets_df.empty:
        left, right = st.columns([1.8, 1.2])
        with left:
            st.subheader("Exposición Financiera por Estado de Auditoría (DPC-STD-008)")
            chart_df = buckets_df.set_index("audit_status")[["total_usd"]]
            st.bar_chart(chart_df, horizontal=True, color="#0071E3")
        with right:
            st.subheader("Resumen Ejecutivo por Estado")
            display_buckets = buckets_df.rename(
                columns={
                    "audit_status": "Estado",
                    "row_count": "Filas",
                    "total_usd": "Total USD",
                }
            )
            st.dataframe(
                display_buckets,
                use_container_width=True,
                hide_index=True,
                column_config={
                    "Filas": st.column_config.NumberColumn("Filas", format="%d"),
                    "Total USD": st.column_config.NumberColumn("Total USD", format="dollar"),
                },
            )

    st.divider()
    st.subheader("Detalle de Activos Auditados")

    f1, f2, f3, f4 = st.columns([2, 2, 1.5, 1.5])
    statuses = ["ALL"] + [b["audit_status"] for b in summary["buckets"]]
    selected_status = f1.selectbox("Estado de auditoría", statuses)
    sheet_filter = f2.text_input("Pestaña exacta (opcional)", placeholder="Ej. Gathering_CAPEX")
    tag_filter = f3.text_input("TAG exacto (opcional)", placeholder="Ej. P-101A")
    missing_only = f4.checkbox("Solo sin especificaciones ERP", value=False)

    params: dict[str, Any] = {"limit": 500, "offset": 0}
    if selected_status != "ALL":
        params["audit_status"] = selected_status
    if sheet_filter.strip():
        params["source_sheet"] = sheet_filter.strip()
    if tag_filter.strip():
        params["tag"] = tag_filter.strip()
    if missing_only:
        params["missing_specs_only"] = True

    assets_payload = _api_get(api_url, "/audit/assets", params=params)
    items = assets_payload["items"]
    st.caption(f"Mostrando {len(items)} de {assets_payload['total_matching']} registros encontrados.")

    if items:
        assets_df = pd.DataFrame(items)
        st.dataframe(
            assets_df,
            use_container_width=True,
            hide_index=True,
            column_config={
                "estimated_usd": st.column_config.NumberColumn("Estimated USD", format="dollar"),
            },
        )
        csv_bytes = assets_df.to_csv(index=False).encode("utf-8")
        st.download_button(
            label="Exportar vista filtrada (CSV)",
            data=csv_bytes,
            file_name="assetguard_audit_filtered.csv",
            mime="text/csv",
        )
    else:
        st.info("No hay activos que coincidan con los filtros actuales.")


def _render_rag_tab(api_url: str) -> None:
    """Render technical document search with mandatory page-level citations."""
    st.subheader("Consulta Técnica con Citas por Página")
    st.caption(
        "Recuperación determinista (BM25 + impulso exacto por TAG) sobre TDRs y datasheets indexados."
    )

    c1, c2, c3 = st.columns([3, 1.2, 0.8])
    query = c1.text_input(
        "Consulta técnica",
        placeholder="Ej. vibration acceptance criteria mm/s, acetylene C2H2 66 kV, API Plan 53B",
    )
    tag = c2.text_input("Filtrar por TAG (opcional)", placeholder="Ej. P-101")
    top_k = c3.number_input("Resultados (Top K)", min_value=1, max_value=10, value=3, step=1)

    if st.button("Buscar evidencia", type="primary") and query.strip():
        params: dict[str, Any] = {"q": query.strip(), "top_k": int(top_k)}
        if tag.strip():
            params["tag"] = tag.strip()

        result = _api_get(api_url, "/rag/query", params=params)

        if result["total_hits"] == 0:
            st.warning(result["grounded_context"])
            return

        st.success(f"Se encontraron {result['total_hits']} fragmentos con sustento documental.")
        for item in result["citations"]:
            tags_label = ", ".join(item["mentioned_tags"]) if item["mentioned_tags"] else "General"
            header = f"{item['citation']} — {item['filename']} (score: {item['score']})"
            with st.expander(header, expanded=True):
                st.markdown(f"**TAGs detectados en la página:** `{tags_label}`")
                st.write(item["excerpt"])


def main() -> None:
    """Entrypoint for the AssetGuard AI Streamlit dashboard."""
    _inject_clean_styles()
    st.title("AssetGuard AI")
    st.caption(
        "Sistema de Auditoría Determinista CAPEX/OPEX (Estándar DPC-STD-008) "
        "y Consulta Documental Trazable"
    )

    with st.sidebar:
        st.header("Conexión Backend")
        api_url = st.text_input("URL de FastAPI", value=DEFAULT_API_URL)
        try:
            health = _api_get(api_url, "/health")
            if health.get("db_ready"):
                st.success("API conectada y base DuckDB operativa")
            else:
                st.warning("API activa, pero DuckDB aún no está inicializado")
        except httpx.HTTPError:
            st.error("No se pudo conectar con FastAPI.")
            st.code("uvicorn assetguard.api.main:app --reload", language="bash")
            st.stop()

    tab_audit, tab_rag = st.tabs(["Auditoría CAPEX/OPEX", "Consulta Documental (RAG)"])
    with tab_audit:
        _render_audit_tab(api_url)
    with tab_rag:
        _render_rag_tab(api_url)


if __name__ == "__main__":
    main()