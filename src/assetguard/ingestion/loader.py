"""Excel-to-DuckDB ingestion pipeline with Pydantic v2 validation."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import duckdb
import pandas as pd
from pydantic import ValidationError

from assetguard.ingestion.models import CapexOpexRecord, MasterAsset

DEFAULT_BASE_DIR = Path(__file__).resolve().parents[3]
DEFAULT_MASTER_PATH = DEFAULT_BASE_DIR / "data" / "raw" / "master_erp_assets.xlsx"
DEFAULT_CAPEX_PATH = DEFAULT_BASE_DIR / "data" / "raw" / "capex_opex_workbooks.xlsx"
DEFAULT_DB_PATH = DEFAULT_BASE_DIR / "data" / "processed" / "assetguard.duckdb"


@dataclass
class RejectedRow:
    """Record of a row that failed Pydantic validation during ingestion."""

    source: str
    row_index: int
    error: str


@dataclass
class IngestionSummary:
    """Execution metrics returned after loading Excel files into DuckDB."""

    db_path: Path
    master_loaded: int
    capex_loaded: int
    sheets_processed: list[str]
    rejected_rows: list[RejectedRow] = field(default_factory=list)


def load_master_erp(path: Path) -> tuple[list[MasterAsset], list[RejectedRow]]:
    """Read and validate the Master ERP Excel sheet."""
    df = pd.read_excel(path, sheet_name="Master_ERP")
    valid: list[MasterAsset] = []
    rejected: list[RejectedRow] = []

    for idx, row in enumerate(df.to_dict(orient="records"), start=2):
        try:
            valid.append(MasterAsset.model_validate(row))
        except ValidationError as exc:
            rejected.append(RejectedRow(source="Master_ERP", row_index=idx, error=str(exc)))

    return valid, rejected


def load_capex_opex(path: Path) -> tuple[list[CapexOpexRecord], list[str], list[RejectedRow]]:
    """Read and validate all sheets from the CAPEX/OPEX workbook."""
    sheets: dict[str, pd.DataFrame] = pd.read_excel(path, sheet_name=None)
    valid: list[CapexOpexRecord] = []
    rejected: list[RejectedRow] = []

    for sheet_name, df in sheets.items():
        for idx, row in enumerate(df.to_dict(orient="records"), start=2):
            payload = {**row, "source_sheet": sheet_name}
            try:
                valid.append(CapexOpexRecord.model_validate(payload))
            except ValidationError as exc:
                rejected.append(RejectedRow(source=sheet_name, row_index=idx, error=str(exc)))

    return valid, list(sheets.keys()), rejected


def ingest_to_duckdb(
    master_path: Path = DEFAULT_MASTER_PATH,
    capex_path: Path = DEFAULT_CAPEX_PATH,
    db_path: Path = DEFAULT_DB_PATH,
) -> IngestionSummary:
    """Validate Excel workbooks and write normalized tables into DuckDB."""
    master_records, master_rejected = load_master_erp(master_path)
    capex_records, sheets, capex_rejected = load_capex_opex(capex_path)

    if not master_records:
        msg = f"No valid Master ERP records found in {master_path}"
        raise ValueError(msg)
    if not capex_records:
        msg = f"No valid CAPEX/OPEX records found in {capex_path}"
        raise ValueError(msg)

    master_df = pd.DataFrame([rec.model_dump(mode="json") for rec in master_records])
    capex_df = pd.DataFrame([rec.model_dump(mode="json") for rec in capex_records])

    db_path.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(str(db_path)) as conn:
        conn.register("master_df_view", master_df)
        conn.execute("CREATE OR REPLACE TABLE master_assets AS SELECT * FROM master_df_view")
        conn.register("capex_df_view", capex_df)
        conn.execute("CREATE OR REPLACE TABLE capex_opex_raw AS SELECT * FROM capex_df_view")

    return IngestionSummary(
        db_path=db_path,
        master_loaded=len(master_records),
        capex_loaded=len(capex_records),
        sheets_processed=sheets,
        rejected_rows=[*master_rejected, *capex_rejected],
    )


if __name__ == "__main__":
    summary = ingest_to_duckdb()
    print(f"DuckDB ready: {summary.db_path}")
    print(f"  - master_assets : {summary.master_loaded} rows")
    print(f"  - capex_opex_raw: {summary.capex_loaded} rows ({len(summary.sheets_processed)} tabs)")
    print(f"  - rejected rows : {len(summary.rejected_rows)}")
