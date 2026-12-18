"""Page-level PDF indexer for AssetGuard AI technical documentation."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import duckdb
import pandas as pd
import pymupdf
from pydantic import BaseModel

from assetguard.ingestion.loader import DEFAULT_BASE_DIR, DEFAULT_DB_PATH

DEFAULT_DOCS_DIR = DEFAULT_BASE_DIR / "data" / "docs"
TAG_MENTION_PATTERN = re.compile(r"\b(?:P|K|V|TR|G)-\d+[A-Z]?\b")


class DocumentChunk(BaseModel):
    """Validated text chunk with exact file and page-level citation metadata."""

    chunk_id: str
    doc_code: str
    filename: str
    page_number: int
    chunk_index: int
    mentioned_tags: str
    content: str


@dataclass
class IndexingSummary:
    """Execution metrics returned after indexing technical PDFs into DuckDB."""

    db_path: Path
    files_indexed: int
    pages_indexed: int
    chunks_created: int


def _extract_doc_code(filename: str) -> str:
    """Derive document code (e.g., DPC-TDR-001) from PDF filename."""
    return filename.split("_", maxsplit=1)[0]


def _chunk_text(text: str, chunk_size: int = 800, overlap: int = 120) -> list[str]:
    """Split normalized page text into overlapping character chunks."""
    cleaned = " ".join(text.split())
    if not cleaned:
        return []
    if len(cleaned) <= chunk_size:
        return [cleaned]

    chunks: list[str] = []
    start = 0
    step = max(1, chunk_size - overlap)
    while start < len(cleaned):
        end = start + chunk_size
        chunks.append(cleaned[start:end].strip())
        if end >= len(cleaned):
            break
        start += step
    return chunks


def extract_pdf_chunks(
    pdf_path: Path,
    chunk_size: int = 800,
    overlap: int = 120,
) -> tuple[list[DocumentChunk], int]:
    """Extract page-level chunks and mentioned asset TAGs from a single PDF."""
    doc_code = _extract_doc_code(pdf_path.name)
    chunks: list[DocumentChunk] = []

    with pymupdf.open(pdf_path) as doc:
        page_count = len(doc)
        for page_num, page in enumerate(doc, start=1):
            raw_text = str(page.get_text("text"))
            page_chunks = _chunk_text(raw_text, chunk_size=chunk_size, overlap=overlap)
            for idx, content in enumerate(page_chunks):
                tags = sorted(set(TAG_MENTION_PATTERN.findall(content)))
                chunk_id = f"{doc_code}_p{page_num}_c{idx}"
                chunks.append(
                    DocumentChunk(
                        chunk_id=chunk_id,
                        doc_code=doc_code,
                        filename=pdf_path.name,
                        page_number=page_num,
                        chunk_index=idx,
                        mentioned_tags=",".join(tags),
                        content=content,
                    )
                )

    return chunks, page_count


def index_documents(
    docs_dir: Path = DEFAULT_DOCS_DIR,
    db_path: Path = DEFAULT_DB_PATH,
    chunk_size: int = 800,
    overlap: int = 120,
) -> IndexingSummary:
    """Index all PDFs in docs_dir into the DuckDB doc_chunks table."""
    pdf_files = sorted(docs_dir.glob("*.pdf"))
    if not pdf_files:
        msg = f"No PDF files found in {docs_dir}"
        raise FileNotFoundError(msg)

    all_chunks: list[DocumentChunk] = []
    total_pages = 0

    for pdf_path in pdf_files:
        file_chunks, page_count = extract_pdf_chunks(
            pdf_path, chunk_size=chunk_size, overlap=overlap
        )
        all_chunks.extend(file_chunks)
        total_pages += page_count

    chunks_df = pd.DataFrame([chunk.model_dump() for chunk in all_chunks])

    db_path.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(str(db_path)) as conn:
        conn.register("chunks_df_view", chunks_df)
        conn.execute("CREATE OR REPLACE TABLE doc_chunks AS SELECT * FROM chunks_df_view")

    return IndexingSummary(
        db_path=db_path,
        files_indexed=len(pdf_files),
        pages_indexed=total_pages,
        chunks_created=len(all_chunks),
    )


if __name__ == "__main__":
    summary = index_documents()
    print(f"PDF indexing completed on {summary.db_path}")
    print(f"  - PDFs indexed  : {summary.files_indexed}")
    print(f"  - Pages indexed : {summary.pages_indexed}")
    print(f"  - Chunks created: {summary.chunks_created}")
