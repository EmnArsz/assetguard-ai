"""Deterministic SQL reconciliation engine powered by DuckDB."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import duckdb

from assetguard.ingestion.loader import DEFAULT_DB_PATH

RECONCILIATION_SQL = """
CREATE OR REPLACE TABLE reconciliation_audit AS
WITH ranked_capex AS (
    SELECT
        *,
        ROW_NUMBER() OVER (
            PARTITION BY source_sheet, normalized_tag
            ORDER BY work_package, raw_tag, estimated_usd
        ) AS sheet_tag_rank
    FROM capex_opex_raw
),
cross_sheet_counts AS (
    SELECT
        normalized_tag,
        COUNT(DISTINCT source_sheet) AS sheets_appearing_in
    FROM capex_opex_raw
    GROUP BY normalized_tag
)
SELECT
    c.source_sheet,
    c.work_package,
    c.raw_tag,
    c.normalized_tag,
    c.budget_type,
    c.estimated_usd,
    c.equipment_description AS raw_description,
    m.area AS master_area,
    m.equipment_type AS master_equipment_type,
    m.status AS master_status,
    m.criticality AS master_criticality,
    m.install_year AS master_install_year,
    COALESCE(m.brand, c.brand) AS resolved_brand,
    COALESCE(m.model, c.model) AS resolved_model,
    COALESCE(m.capacity, c.capacity) AS resolved_capacity,
    c.field_notes,
    (c.sheet_tag_rank > 1) AS is_duplicate_in_sheet,
    COALESCE(x.sheets_appearing_in, 1) AS cross_sheet_count,
    CASE
        WHEN c.sheet_tag_rank > 1 THEN 'DUPLICATE_IN_SHEET'
        WHEN m.tag IS NULL THEN 'NOT_FOUND_IN_MASTER'
        WHEN m.status IN ('SCRAP', 'DECOMMISSIONED') THEN 'EXCLUDED_STATUS'
        WHEN m.status = 'UNDER_REVIEW' THEN 'QUARANTINE_UNDER_REVIEW'
        ELSE 'MATCHED_ACTIVE'
    END AS audit_status,
    CASE
        WHEN m.tag IS NOT NULL AND (m.model IS NULL OR m.capacity IS NULL) THEN TRUE
        ELSE FALSE
    END AS has_missing_master_specs
FROM ranked_capex AS c
LEFT JOIN master_assets AS m
    ON c.normalized_tag = m.tag
LEFT JOIN cross_sheet_counts AS x
    ON c.normalized_tag = x.normalized_tag;

CREATE OR REPLACE TABLE reconciliation_summary AS
SELECT
    audit_status,
    COUNT(*) AS row_count,
    ROUND(SUM(estimated_usd), 2) AS total_usd
FROM reconciliation_audit
GROUP BY audit_status
ORDER BY total_usd DESC;
"""


@dataclass
class AuditBucket:
    """Aggregated count and USD exposure for a single audit status."""

    audit_status: str
    row_count: int
    total_usd: float


@dataclass
class ReconciliationReport:
    """High-level KPIs produced by the deterministic reconciliation run."""

    db_path: Path
    total_rows: int
    total_requested_usd: float
    approved_active_usd: float
    flagged_or_excluded_usd: float
    missing_master_specs_rows: int
    buckets: list[AuditBucket]


def run_reconciliation(db_path: Path = DEFAULT_DB_PATH) -> ReconciliationReport:
    """Execute SQL reconciliation rules and persist audit tables in DuckDB."""
    if not db_path.exists():
        msg = f"DuckDB database not found at {db_path}. Run ingestion first."
        raise FileNotFoundError(msg)

    with duckdb.connect(str(db_path)) as conn:
        conn.execute(RECONCILIATION_SQL)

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
        AuditBucket(audit_status=str(row[0]), row_count=int(row[1]), total_usd=float(row[2]))
        for row in bucket_rows
    ]
    total_rows = sum(b.row_count for b in buckets)
    total_requested = round(sum(b.total_usd for b in buckets), 2)
    approved_active = round(
        sum(b.total_usd for b in buckets if b.audit_status == "MATCHED_ACTIVE"), 2
    )
    flagged_or_excluded = round(total_requested - approved_active, 2)

    return ReconciliationReport(
        db_path=db_path,
        total_rows=total_rows,
        total_requested_usd=total_requested,
        approved_active_usd=approved_active,
        flagged_or_excluded_usd=flagged_or_excluded,
        missing_master_specs_rows=int(missing_specs[0]) if missing_specs else 0,
        buckets=buckets,
    )


if __name__ == "__main__":
    report = run_reconciliation()
    print(f"Reconciliation completed on {report.db_path}")
    print(f"  - Total CAPEX/OPEX rows : {report.total_rows}")
    print(f"  - Total Requested USD   : ${report.total_requested_usd:,.2f}")
    print(f"  - Approved ACTIVE USD   : ${report.approved_active_usd:,.2f}")
    print(f"  - Flagged/Excluded USD  : ${report.flagged_or_excluded_usd:,.2f}")
    print(f"  - Active missing specs  : {report.missing_master_specs_rows} rows (no hallucination)")
    print("  - Breakdown:")
    for bucket in report.buckets:
        print(f"      * {bucket.audit_status:<24} {bucket.row_count:>4} rows | ${bucket.total_usd:>12,.2f}")
