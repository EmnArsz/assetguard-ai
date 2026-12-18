"""Deterministic page-level citation retriever over DuckDB doc_chunks."""

from __future__ import annotations

import math
import re
from collections import Counter
from pathlib import Path

import duckdb
from pydantic import BaseModel

from assetguard.ingestion.loader import DEFAULT_DB_PATH
from assetguard.rag.indexer import TAG_MENTION_PATTERN

TOKEN_PATTERN = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)?")
STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "de",
        "del",
        "el",
        "en",
        "for",
        "from",
        "in",
        "is",
        "la",
        "las",
        "los",
        "of",
        "on",
        "or",
        "para",
        "que",
        "the",
        "to",
        "what",
        "which",
        "with",
    }
)


class CitationResult(BaseModel):
    """Retrieved document chunk with mandatory page-level citation metadata."""

    chunk_id: str
    doc_code: str
    filename: str
    page_number: int
    citation: str
    score: float
    mentioned_tags: list[str]
    excerpt: str


def _tokenize(text: str) -> list[str]:
    """Extract lowercase alphanumeric tokens while filtering basic stopwords."""
    return [tok for tok in TOKEN_PATTERN.findall(text.lower()) if tok not in STOPWORDS]


def _load_chunks(db_path: Path) -> list[dict[str, str | int]]:
    """Fetch indexed document chunks from DuckDB."""
    if not db_path.exists():
        msg = f"DuckDB database not found at {db_path}. Run indexer first."
        raise FileNotFoundError(msg)

    with duckdb.connect(str(db_path), read_only=True) as conn:
        rows = conn.execute(
            """
            SELECT chunk_id, doc_code, filename, page_number, mentioned_tags, content
            FROM doc_chunks
            ORDER BY doc_code, page_number, chunk_index
            """
        ).fetchall()

    return [
        {
            "chunk_id": str(r[0]),
            "doc_code": str(r[1]),
            "filename": str(r[2]),
            "page_number": int(r[3]),
            "mentioned_tags": str(r[4] or ""),
            "content": str(r[5]),
        }
        for r in rows
    ]


def retrieve_citations(
    query: str,
    db_path: Path = DEFAULT_DB_PATH,
    top_k: int = 3,
    tag_filter: str | None = None,
) -> list[CitationResult]:
    """Rank indexed PDF chunks with BM25 plus exact TAG boosting."""
    chunks = _load_chunks(db_path)
    if not chunks:
        return []

    query_tokens = _tokenize(query)
    query_tags = set(TAG_MENTION_PATTERN.findall(query.upper()))
    if tag_filter:
        query_tags.add(tag_filter.strip().upper())

    if not query_tokens and not query_tags:
        return []

    tokenized_docs = [_tokenize(str(c["content"])) for c in chunks]
    num_docs = len(tokenized_docs)
    avg_len = sum(len(doc) for doc in tokenized_docs) / max(1, num_docs)

    doc_freqs: Counter[str] = Counter()
    for doc in tokenized_docs:
        doc_freqs.update(set(doc))

    k1 = 1.5
    b = 0.75
    scored: list[tuple[float, dict[str, str | int]]] = []

    for chunk, doc_tokens in zip(chunks, tokenized_docs, strict=True):
        chunk_tags = {t for t in str(chunk["mentioned_tags"]).split(",") if t}
        if tag_filter and tag_filter.strip().upper() not in chunk_tags:
            continue

        tf = Counter(doc_tokens)
        doc_len = len(doc_tokens)
        bm25_score = 0.0

        for token in query_tokens:
            freq = tf.get(token, 0)
            if freq == 0:
                continue
            df = doc_freqs[token]
            idf = math.log(1.0 + (num_docs - df + 0.5) / (df + 0.5))
            denom = freq + k1 * (1.0 - b + b * (doc_len / max(1.0, avg_len)))
            bm25_score += idf * (freq * (k1 + 1.0)) / denom

        tag_overlap = len(query_tags & chunk_tags)
        total_score = bm25_score + (3.0 * tag_overlap)

        if total_score > 0.0:
            scored.append((round(total_score, 4), chunk))

    scored.sort(key=lambda item: (-item[0], str(item[1]["doc_code"]), int(item[1]["page_number"])))

    results: list[CitationResult] = []
    for score, chunk in scored[:top_k]:
        doc_code = str(chunk["doc_code"])
        page_num = int(chunk["page_number"])
        tags_list = [t for t in str(chunk["mentioned_tags"]).split(",") if t]
        results.append(
            CitationResult(
                chunk_id=str(chunk["chunk_id"]),
                doc_code=doc_code,
                filename=str(chunk["filename"]),
                page_number=page_num,
                citation=f"[{doc_code}, p. {page_num}]",
                score=score,
                mentioned_tags=tags_list,
                excerpt=str(chunk["content"]),
            )
        )
    return results


def format_grounded_context(results: list[CitationResult]) -> str:
    """Format retrieved chunks with explicit page-level citations for audit or LLM prompts."""
    if not results:
        return "NO_EVIDENCE_FOUND: No matching excerpts in indexed technical documents."

    lines = []
    for item in results:
        lines.append(f"{item.citation} ({item.filename}, score={item.score}): {item.excerpt}")
    return "\n\n".join(lines)


if __name__ == "__main__":
    sample_queries = [
        "vibration acceptance criteria mm/s bearing temperature",
        "acetylene C2H2 DGA limit 66 kV transformer",
        "P-101 mechanical seal API Plan 53B",
    ]
    for q in sample_queries:
        print(f"\nQuery: {q}")
        hits = retrieve_citations(q, top_k=2)
        for hit in hits:
            snippet = hit.excerpt[:140] + ("..." if len(hit.excerpt) > 140 else "")
            print(f"  - {hit.citation} (score={hit.score}) | {snippet}")
