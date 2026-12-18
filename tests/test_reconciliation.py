"""Unit and integration tests for ingestion and deterministic SQL reconciliation."""

from __future__ import annotations

from pathlib import Path

import duckdb
import pandas as pd
import pytest

from assetguard.ingestion.loader import ingest_to_duckdb
from assetguard.ingestion.models import CapexOpexRecord, normalize_tag
from assetguard.reconciliation.engine import run_reconciliation


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("  p 101a ", "P-101A"),
        ("tr104", "TR-104"),
        ("K_102b", "K-102B"),
        ("V-200", "V-200"),
    ],
)
def test_normalize_tag_variants(raw: str, expected: str) -> None:
    """Dirty TAG variants normalize to canonical PREFIX-NUMBER[SUFFIX]."""
    assert normalize_tag(raw) == expected


def test_normalize_tag_rejects_invalid_format() -> None:
    """Malformed TAGs raise ValueError instead of passing silently."""
    with pytest.raises(ValueError, match="Invalid TAG format"):
        normalize_tag("INVALID_TAG_NO_NUMBERS")


def test_capex_record_sanitizes_nan_and_blanks() -> None:
    """NaN and blank strings convert to None to enforce the zero-invention rule."""
    record = CapexOpexRecord(
        source_sheet="Gathering_CAPEX",
        Work_Package="WP-10",
        TAG=" p_101a ",
        Equipment_Description="Centrifugal Pump",
        Brand=float("nan"),
        Model="   ",
        Capacity="None",
        Budget_Type="CAPEX",
        Estimated_USD=25000.0,
        Field_Notes="",
    )
    assert record.normalized_tag == "P-101A"
    assert record.brand is None
    assert record.model is None
    assert record.capacity is None
    assert record.field_notes is None


def test_full_reconciliation_audit_buckets_and_no_hallucination(tmp_path: Path) -> None:
    """End-to-end Excel -> DuckDB -> SQL audit verifies all 5 buckets and exact USD totals."""
    master_path = tmp_path / "master.xlsx"
    capex_path = tmp_path / "capex.xlsx"
    db_path = tmp_path / "test_assetguard.duckdb"

    master_df = pd.DataFrame(
        [
            {
                "TAG": "P-101A",
                "Area": "Gathering",
                "Equipment_Type": "Centrifugal Pump",
                "Brand": "Sulzer",
                "Model": "CPT-200",
                "Capacity": "120 m3/h @ 85 m",
                "Status": "ACTIVE",
                "Criticality": "High",
                "Install_Year": "2018",
            },
            {
                "TAG": "P-102",
                "Area": "Gathering",
                "Equipment_Type": "Centrifugal Pump",
                "Brand": "Flowserve",
                "Model": None,
                "Capacity": None,
                "Status": "ACTIVE",
                "Criticality": "Medium",
                "Install_Year": "2015",
            },
            {
                "TAG": "K-201",
                "Area": "Compression",
                "Equipment_Type": "Reciprocating Compressor",
                "Brand": "Ariel",
                "Model": "JGK/4",
                "Capacity": "12 MMSCFD @ 950 psig",
                "Status": "SCRAP",
                "Criticality": "High",
                "Install_Year": "2010",
            },
            {
                "TAG": "V-301",
                "Area": "Gathering",
                "Equipment_Type": "Three-Phase Separator",
                "Brand": "Frames",
                "Model": "SEP-3P-1200",
                "Capacity": "15,000 BPD",
                "Status": "DECOMMISSIONED",
                "Criticality": "Low",
                "Install_Year": "2009",
            },
            {
                "TAG": "TR-401",
                "Area": "Power Generation",
                "Equipment_Type": "Power Transformer",
                "Brand": "ABB",
                "Model": "GEAFOL-15MVA",
                "Capacity": "15 MVA",
                "Status": "UNDER_REVIEW",
                "Criticality": "High",
                "Install_Year": "2016",
            },
        ]
    )
    master_df.to_excel(master_path, index=False, sheet_name="Master_ERP")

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
                "Estimated_USD": 10000.0,
                "Field_Notes": None,
            },
            {
                "Work_Package": "WP-11",
                "TAG": "P101A",
                "Equipment_Description": "Centrifugal Pump",
                "Brand": None,
                "Model": None,
                "Capacity": None,
                "Budget_Type": "CAPEX",
                "Estimated_USD": 10000.0,
                "Field_Notes": "Duplicate entry",
            },
            {
                "Work_Package": "WP-12",
                "TAG": "p 102",
                "Equipment_Description": "Centrifugal Pump",
                "Brand": None,
                "Model": None,
                "Capacity": None,
                "Budget_Type": "CAPEX",
                "Estimated_USD": 20000.0,
                "Field_Notes": None,
            },
            {
                "Work_Package": "WP-13",
                "TAG": "k-201",
                "Equipment_Description": "Reciprocating Compressor",
                "Brand": None,
                "Model": None,
                "Capacity": None,
                "Budget_Type": "CAPEX",
                "Estimated_USD": 15000.0,
                "Field_Notes": None,
            },
            {
                "Work_Package": "WP-14",
                "TAG": "V_301",
                "Equipment_Description": "Three-Phase Separator",
                "Brand": None,
                "Model": None,
                "Capacity": None,
                "Budget_Type": "CAPEX",
                "Estimated_USD": 5000.0,
                "Field_Notes": None,
            },
            {
                "Work_Package": "WP-15",
                "TAG": "tr 401",
                "Equipment_Description": "Power Transformer",
                "Brand": None,
                "Model": None,
                "Capacity": None,
                "Budget_Type": "CAPEX",
                "Estimated_USD": 30000.0,
                "Field_Notes": None,
            },
            {
                "Work_Package": "WP-16",
                "TAG": "P-999X",
                "Equipment_Description": "Unverified Legacy Asset",
                "Brand": None,
                "Model": None,
                "Capacity": None,
                "Budget_Type": "CAPEX",
                "Estimated_USD": 8000.0,
                "Field_Notes": "Ghost TAG",
            },
        ]
    )

    overhaul_df = pd.DataFrame(
        [
            {
                "Work_Package": "WP-20",
                "TAG": "P-101A",
                "Equipment_Description": "Centrifugal Pump",
                "Brand": None,
                "Model": None,
                "Capacity": None,
                "Budget_Type": "OPEX",
                "Estimated_USD": 12000.0,
                "Field_Notes": "Cross-sheet valid scope",
            }
        ]
    )

    with pd.ExcelWriter(capex_path, engine="openpyxl") as writer:
        gathering_df.to_excel(writer, index=False, sheet_name="Gathering_CAPEX")
        overhaul_df.to_excel(writer, index=False, sheet_name="General_Overhaul")

    ingestion = ingest_to_duckdb(master_path=master_path, capex_path=capex_path, db_path=db_path)
    assert ingestion.master_loaded == 5
    assert ingestion.capex_loaded == 8
    assert ingestion.rejected_rows == []

    report = run_reconciliation(db_path=db_path)
    assert report.total_rows == 8
    assert report.total_requested_usd == 110000.0
    assert report.approved_active_usd == 42000.0
    assert report.flagged_or_excluded_usd == 68000.0
    assert report.missing_master_specs_rows == 1

    buckets = {b.audit_status: (b.row_count, b.total_usd) for b in report.buckets}
    assert buckets == {
        "MATCHED_ACTIVE": (3, 42000.0),
        "QUARANTINE_UNDER_REVIEW": (1, 30000.0),
        "EXCLUDED_STATUS": (2, 20000.0),
        "DUPLICATE_IN_SHEET": (1, 10000.0),
        "NOT_FOUND_IN_MASTER": (1, 8000.0),
    }

    with duckdb.connect(str(db_path), read_only=True) as conn:
        p102_row = conn.execute(
            """
            SELECT resolved_brand, resolved_model, resolved_capacity, has_missing_master_specs
            FROM reconciliation_audit
            WHERE normalized_tag = 'P-102'
            """
        ).fetchone()
        assert p102_row == ("Flowserve", None, None, True)

        cross_sheet = conn.execute(
            """
            SELECT cross_sheet_count
            FROM reconciliation_audit
            WHERE normalized_tag = 'P-101A' AND source_sheet = 'General_Overhaul'
            """
        ).fetchone()
        assert cross_sheet == (2,)


def test_run_reconciliation_missing_db_raises(tmp_path: Path) -> None:
    """Running reconciliation without an initialized database raises FileNotFoundError."""
    with pytest.raises(FileNotFoundError, match="DuckDB database not found"):
        run_reconciliation(db_path=tmp_path / "does_not_exist.duckdb")
