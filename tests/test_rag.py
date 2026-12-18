"""Unit and integration tests for page-level PDF indexing and RAG citation retrieval."""

from __future__ import annotations

from pathlib import Path

import pytest
from fpdf import FPDF

from assetguard.rag.indexer import index_documents
from assetguard.rag.retriever import format_grounded_context, retrieve_citations


def _create_sample_pdf(path: Path, pages: list[str]) -> None:
    """Create a small multi-page PDF for deterministic RAG testing."""
    pdf = FPDF()
    pdf.set_font("Helvetica", size=11)
    for page_text in pages:
        pdf.add_page()
        pdf.multi_cell(0, 8, page_text)
    pdf.output(str(path))


def test_index_and_retrieve_page_level_citations(tmp_path: Path) -> None:
    """Indexing multi-page PDFs preserves exact page citations and TAG filtering."""
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()
    db_path = tmp_path / "rag_test.duckdb"

    _create_sample_pdf(
        docs_dir / "DPC-TDR-001_Rotating.pdf",
        [
            "DPC-TDR-001 Scope of Work for rotating equipment reactivation.",
            "Section 3: Vibration Acceptance Criteria max 2.8 mm/s RMS and bearing temperature 80 C.",
        ],
    )
    _create_sample_pdf(
        docs_dir / "DPC-DS-003_Pumps.pdf",
        [
            "DPC-DS-003 Datasheet for Transfer Pump P-101 with API Plan 53B mechanical seal.",
        ],
    )

    summary = index_documents(docs_dir=docs_dir, db_path=db_path)
    assert summary.files_indexed == 2
    assert summary.pages_indexed == 3
    assert summary.chunks_created == 3

    vib_hits = retrieve_citations(
        "vibration acceptance criteria 2.8 mm/s",
        db_path=db_path,
        top_k=2,
    )
    assert len(vib_hits) >= 1
    assert vib_hits[0].citation == "[DPC-TDR-001, p. 2]"
    assert vib_hits[0].page_number == 2

    tag_hits = retrieve_citations(
        "mechanical seal API Plan 53B",
        db_path=db_path,
        top_k=3,
        tag_filter="P-101",
    )
    assert len(tag_hits) == 1
    assert tag_hits[0].citation == "[DPC-DS-003, p. 1]"
    assert "P-101" in tag_hits[0].mentioned_tags


def test_retrieve_no_evidence_returns_safe_message(tmp_path: Path) -> None:
    """Unrelated queries return empty hits and an explicit NO_EVIDENCE_FOUND context."""
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()
    db_path = tmp_path / "rag_empty_query.duckdb"

    _create_sample_pdf(
        docs_dir / "DPC-TDR-002_Electrical.pdf",
        ["Dissolved Gas Analysis DGA acetylene C2H2 limit for 66 kV transformer TR-101."],
    )
    index_documents(docs_dir=docs_dir, db_path=db_path)

    hits = retrieve_citations("quantum submarine recipe", db_path=db_path, top_k=3)
    assert hits == []
    assert format_grounded_context(hits).startswith("NO_EVIDENCE_FOUND")


def test_index_documents_empty_dir_raises(tmp_path: Path) -> None:
    """Indexing a directory without PDFs raises FileNotFoundError."""
    with pytest.raises(FileNotFoundError, match="No PDF files found"):
        index_documents(docs_dir=tmp_path, db_path=tmp_path / "unused.duckdb")
