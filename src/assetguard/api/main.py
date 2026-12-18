"""FastAPI service exposing AssetGuard AI reconciliation and page-level RAG endpoints."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import duckdb
from fastapi import Depends, FastAPI, HTTPException, Query
from pydantic import BaseModel

from assetguard.ingestion.loader import DEFAULT_DB_PATH
from assetguard.rag.retriever import (
    CitationResult,
    format_grounded_context,
    retrieve_citations,
)

app = FastAPI(
    title="AssetGuard AI API",
    version="0.1.0",
    description=(
        "Deterministic industrial asset reconciliation (DPC-STD-008) "
        "and page-level cited technical RAG."
    ),
)


def get_db_path() -> Path:
    """Dependency returning the active DuckDB database path."""
    return DEFAULT_DB_PATH


DbPathDep = Annotated[Path, Depends(get_db_path)]


class HealthResponse(BaseModel):
    """Service health and database availability status."""

    status: str
    db_ready: bool
    db_path: str


class AuditBucketResponse(BaseModel):
    """Aggregated count and USD exposure for a single audit status."""

    audit_status: str
    row_count: int
    total_usd: float


class AuditSummaryResponse(BaseModel):
    """High-level KPIs from the deterministic reconciliation run."""

    total_rows: int
    total_requested_usd: float
    approved_active_usd: float
    flagged_or_excluded_usd: float
    missing_master_specs_rows: int
    buckets: list[AuditBucketResponse]


class AuditedAssetResponse(BaseModel):
    """Row-level reconciled asset record from DuckDB."""

    source_sheet: str
    work_package: str
    raw_tag: str
    normalized_tag: str
    budget_type: str
    estimated_usd: float
    raw_description: str
    master_area: str | None
    master_status: str | None
    resolved_brand: str | None
    resolved_model: str | None
    resolved_capacity: str | None
    is_duplicate_in_sheet: bool
    cross_sheet_count: int
    audit_status: str
    has_missing_master_specs: bool


class AssetListResponse(BaseModel):
    """Paginated list of audited asset rows."""

    total_matching: int
    limit: int
    offset: int
    items: list[AuditedAssetResponse]


class RagQueryResponse(BaseModel):
    """Grounded technical document retrieval response with mandatory citations."""

    query: str
    tag_filter: str | None
    total_hits: int
    grounded_context: str
    citations: list[CitationResult]


def _require_db(db_path: Path) -> None:
    """Raise HTTP 503 if the DuckDB database has not been initialized."""
    if not db_path.exists():
        raise HTTPException(
            status_code=503,
            detail=f"DuckDB database not found at {db_path}. Run ingestion and reconciliation first.",
        )


@app.get("/health", response_model=HealthResponse, tags=["system"])
def health_check(db_path: DbPathDep) -> HealthResponse:
    """Verify API liveness and DuckDB readiness."""
    return HealthResponse(
        status="ok",
        db_ready=db_path.exists(),
        db_path=str(db_path),
    )


@app.get("/audit/summary", response_model=AuditSummaryResponse, tags=["audit"])
def get_audit_summary(db_path: DbPathDep) -> AuditSummaryResponse:
    """Return high-level financial KPIs and breakdown by audit status."""
    _require_db(db_path)

    with duckdb.connect(str(db_path), read_only=True) as conn:
        bucket_rows = conn.execute(
            "SELECT audit_status, row_count, total_usd FROM reconciliation_summary"
        ).fetchall()
        missing_specs = conn.execute(
            """
            SELECT COUNT(*)
            FROM reconciliation_audit
            WHERE audit_status = 'MATCHED_ACTIVE' AND has_missing_master_specs = TRUE
            """
        ).fetchone()

    buckets = [
        AuditBucketResponse(
            audit_status=str(row[0]),
            row_count=int(row[1]),
            total_usd=float(row[2]),
        )
        for row in bucket_rows
    ]
    total_rows = sum(b.row_count for b in buckets)
    total_requested = round(sum(b.total_usd for b in buckets), 2)
    approved_active = round(
        sum(b.total_usd for b in buckets if b.audit_status == "MATCHED_ACTIVE"), 2
    )
    flagged_or_excluded = round(total_requested - approved_active, 2)

    return AuditSummaryResponse(
        total_rows=total_rows,
        total_requested_usd=total_requested,
        approved_active_usd=approved_active,
        flagged_or_excluded_usd=flagged_or_excluded,
        missing_master_specs_rows=int(missing_specs[0]) if missing_specs else 0,
        buckets=buckets,
    )


@app.get("/audit/assets", response_model=AssetListResponse, tags=["audit"])
def list_audited_assets(
    db_path: DbPathDep,
    audit_status: Annotated[str | None, Query(description="Filter by audit_status bucket")] = None,
    source_sheet: Annotated[str | None, Query(description="Filter by CAPEX/OPEX sheet")] = None,
    tag: Annotated[str | None, Query(description="Filter by exact normalized TAG")] = None,
    missing_specs_only: Annotated[
        bool, Query(description="Return only rows with missing Master ERP specs")
    ] = False,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AssetListResponse:
    """Query reconciled assets with optional filters and pagination."""
    _require_db(db_path)

    where_clauses: list[str] = []
    params: list[object] = []

    if audit_status:
        where_clauses.append("audit_status = ?")
        params.append(audit_status.strip().upper())
    if source_sheet:
        where_clauses.append("source_sheet = ?")
        params.append(source_sheet.strip())
    if tag:
        where_clauses.append("normalized_tag = ?")
        params.append(tag.strip().upper())
    if missing_specs_only:
        where_clauses.append("has_missing_master_specs = TRUE")

    where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

    with duckdb.connect(str(db_path), read_only=True) as conn:
        count_row = conn.execute(
            f"SELECT COUNT(*) FROM reconciliation_audit {where_sql}",
            params,
        ).fetchone()
        total_matching = int(count_row[0]) if count_row else 0

        rows = conn.execute(
            f"""
            SELECT
                source_sheet,
                work_package,
                raw_tag,
                normalized_tag,
                budget_type,
                estimated_usd,
                raw_description,
                master_area,
                master_status,
                resolved_brand,
                resolved_model,
                resolved_capacity,
                is_duplicate_in_sheet,
                cross_sheet_count,
                audit_status,
                has_missing_master_specs
            FROM reconciliation_audit
            {where_sql}
            ORDER BY estimated_usd DESC, normalized_tag ASC
            LIMIT ? OFFSET ?
            """,
            [*params, limit, offset],
        ).fetchall()

    items = [
        AuditedAssetResponse(
            source_sheet=str(r[0]),
            work_package=str(r[1]),
            raw_tag=str(r[2]),
            normalized_tag=str(r[3]),
            budget_type=str(r[4]),
            estimated_usd=float(r[5]),
            raw_description=str(r[6]),
            master_area=str(r[7]) if r[7] is not None else None,
            master_status=str(r[8]) if r[8] is not None else None,
            resolved_brand=str(r[9]) if r[9] is not None else None,
            resolved_model=str(r[10]) if r[10] is not None else None,
            resolved_capacity=str(r[11]) if r[11] is not None else None,
            is_duplicate_in_sheet=bool(r[12]),
            cross_sheet_count=int(r[13]),
            audit_status=str(r[14]),
            has_missing_master_specs=bool(r[15]),
        )
        for r in rows
    ]

    return AssetListResponse(
        total_matching=total_matching,
        limit=limit,
        offset=offset,
        items=items,
    )


@app.get("/rag/query", response_model=RagQueryResponse, tags=["rag"])
def query_technical_docs(
    db_path: DbPathDep,
    q: Annotated[str, Query(min_length=2, description="Technical query for TDRs/datasheets")],
    top_k: Annotated[int, Query(ge=1, le=10)] = 3,
    tag: Annotated[str | None, Query(description="Optional exact TAG filter (e.g., P-101)")] = None,
) -> RagQueryResponse:
    """Retrieve page-level cited excerpts from indexed technical PDFs."""
    _require_db(db_path)

    hits = retrieve_citations(
        query=q,
        db_path=db_path,
        top_k=top_k,
        tag_filter=tag,
    )
    return RagQueryResponse(
        query=q,
        tag_filter=tag.strip().upper() if tag else None,
        total_hits=len(hits),
        grounded_context=format_grounded_context(hits),
        citations=hits,
    )
