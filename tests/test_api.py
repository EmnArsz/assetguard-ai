"""Integration tests for the AssetGuard AI FastAPI service."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from fpdf import FPDF

from assetguard.api.main import app, get_db_path
from assetguard.ingestion.loader import ingest_to_duckdb
from assetguard.rag.indexer import index_documents
from assetguard.reconciliation.engine import run_reconciliation


def _build_temp_db(tmp_path: Path) -> Path:
    """Create a minimal end-to-end DuckDB database with reconciliation and RAG tables."""
    master_path = tmp_path / "master.xlsx"
    capex_path = tmp_path / "capex.xlsx"
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()
    db_path = tmp_path / "api_test.duckdb"

    pd.DataFrame(
        [
            {
                "TAG": "P-101A",
                "Area": "Gathering",
                "Equipment_Type": "Centrifugal Pump",
                "Brand": "Sulzer",
                "Model": None,
                "Capacity": None,
                "Status": "ACTIVE",
                "Criticality": "High",
                "Install_Year": "2018",
            },
            {
                "TAG": "K-201",
                "Area": "Compression",
                "Equipment_Type": "Reciprocating Compressor",
                "Brand": "Ariel",
                "Model": "JGK/4",
                "Capacity": "12 MMSCFD",
                "Status": "SCRAP",
                "Criticality": "High",
                "Install_Year": "2010",
            },
        ]
    ).to_excel(master_path, index=False, sheet_name="Master_ERP")

    gathering_df = pd.DataFrame(
        [
            {
                "Work_Package": "WP-10",
                "TAG": " p_101a ",
                "Equipment_Description": "Centrifugal Pump",
                "Brand": None,
                "Model": None,
                "Capacity": None,
                "Budget_Type": "CAPEX",
                "Estimated_USD": 50000.0,
                "Field_Notes": None,
            },
            {
                "Work_Package": "WP-11",
                "TAG": "K-201",
                "Equipment_Description": "Reciprocating Compressor",
                "Brand": None,
                "Model": None,
                "Capacity": None,
                "Budget_Type": "CAPEX",
                "Estimated_USD": 30000.0,
                "Field_Notes": None,
            },
            {
                "Work_Package": "WP-12",
                "TAG": "P-999",
                "Equipment_Description": "Unknown Pump",
                "Brand": None,
                "Model": None,
                "Capacity": None,
                "Budget_Type": "OPEX",
                "Estimated_USD": 10000.0,
                "Field_Notes": "Ghost TAG",
            },
        ]
    )
    with pd.ExcelWriter(capex_path, engine="openpyxl") as writer:
        gathering_df.to_excel(writer, index=False, sheet_name="Gathering_CAPEX")

    ingest_to_duckdb(master_path=master_path, capex_path=capex_path, db_path=db_path)
    run_reconciliation(db_path=db_path)

    pdf = FPDF()
    pdf.set_font("Helvetica", size=11)
    pdf.add_page()
    pdf.multi_cell(0, 8, "DPC-DS-003 Datasheet for Transfer Pump P-101A with API Plan 53B seal.")
    pdf.output(str(docs_dir / "DPC-DS-003_Pumps.pdf"))
    index_documents(docs_dir=docs_dir, db_path=db_path)

    return db_path


@pytest.fixture
def api_client(tmp_path: Path) -> Iterator[TestClient]:
    """Provide a FastAPI TestClient wired to an isolated temporary DuckDB."""
    db_path = _build_temp_db(tmp_path)
    app.dependency_overrides[get_db_path] = lambda: db_path
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def test_health_and_audit_summary(api_client: TestClient) -> None:
    """Health and summary endpoints return expected KPIs and audit buckets."""
    health = api_client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    assert health.json()["db_ready"] is True

    summary = api_client.get("/audit/summary")
    assert summary.status_code == 200
    payload = summary.json()
    assert payload["total_rows"] == 3
    assert payload["total_requested_usd"] == 90000.0
    assert payload["approved_active_usd"] == 50000.0
    assert payload["flagged_or_excluded_usd"] == 40000.0
    assert payload["missing_master_specs_rows"] == 1


def test_list_audited_assets_filters(api_client: TestClient) -> None:
    """Audit assets endpoint supports status, TAG, and missing-specs filtering."""
    resp = api_client.get("/audit/assets", params={"audit_status": "NOT_FOUND_IN_MASTER"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["total_matching"] == 1
    assert data["items"][0]["normalized_tag"] == "P-999"

    missing = api_client.get("/audit/assets", params={"missing_specs_only": "true"})
    assert missing.status_code == 200
    assert missing.json()["total_matching"] == 1
    assert missing.json()["items"][0]["normalized_tag"] == "P-101A"


def test_rag_query_citations_and_no_evidence(api_client: TestClient) -> None:
    """RAG endpoint returns page-level citations and explicit no-evidence message."""
    hit_resp = api_client.get("/rag/query", params={"q": "API Plan 53B seal", "tag": "P-101A"})
    assert hit_resp.status_code == 200
    hit_data = hit_resp.json()
    assert hit_data["total_hits"] == 1
    assert hit_data["citations"][0]["citation"] == "[DPC-DS-003, p. 1]"

    miss_resp = api_client.get("/rag/query", params={"q": "quantum submarine recipe"})
    assert miss_resp.status_code == 200
    assert miss_resp.json()["total_hits"] == 0
    assert miss_resp.json()["grounded_context"].startswith("NO_EVIDENCE_FOUND")


def test_missing_db_returns_503(tmp_path: Path) -> None:
    """Endpoints return HTTP 503 when the DuckDB file has not been created."""
    app.dependency_overrides[get_db_path] = lambda: tmp_path / "missing.duckdb"
    try:
        client = TestClient(app)
        resp = client.get("/audit/summary")
        assert resp.status_code == 503
    finally:
        app.dependency_overrides.clear()
