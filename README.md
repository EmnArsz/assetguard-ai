# AssetGuard AI

Deterministic industrial asset reconciliation (**DPC-STD-008**) and page-level cited technical RAG for CAPEX/OPEX auditing.

AssetGuard AI audits multi-sheet industrial CAPEX/OPEX budget workbooks against a Master ERP asset registry using deterministic SQL in **DuckDB**, enforces zero-hallucination data hygiene, and pairs financial findings with traceable, page-level citations (`[DOC_CODE, p. X]`) extracted from technical PDFs (TDRs and equipment datasheets).

> **Note:** All datasets, asset tags, budgets, and technical documents in this repository are **100% synthetic** and created for portfolio demonstration.

---

## Architecture

```text
Excel Workbooks (Master ERP + CAPEX/OPEX)      Technical PDFs (TDRs & Datasheets)
                  │                                           │
                  ▼                                           ▼
     ingestion/loader.py (Pydantic v2)              rag/indexer.py (PyMuPDF)
                  │                                           │
                  ▼                                           ▼
  reconciliation/engine.py (DuckDB SQL)           doc_chunks table (DuckDB)
                  │                                           │
                  └──────────────► assetguard.duckdb ◄────────┘
                                           │
                                           ▼
                            api/main.py (FastAPI + OpenAPI)
                                           │
                                           ▼
                          app/streamlit_app.py (Streamlit UI)
```

### Core Engineering Principles
* **Deterministic Auditing over Probabilistic Guessing:** Financial reconciliation, TAG normalization, duplicate detection, and status filtering run as reproducible SQL rules in DuckDB—never delegated to an LLM.
* **Zero-Hallucination Policy:** Missing Master ERP specifications (`Brand`, `Model`, `Capacity`) are flagged explicitly rather than imputed; technical RAG queries with no matching evidence return `NO_EVIDENCE_FOUND`.
* **Mandatory Page-Level Traceability:** PDF indexing preserves exact page numbers and extracts equipment TAG mentions per page, combining **BM25** lexical scoring with **exact TAG boosting**.
* **Decoupled Service Layer:** FastAPI exposes typed Pydantic v2 contracts via dependency-injected DuckDB paths (`Depends`), allowing Streamlit, BI tools, or automated pipelines to consume the same backend independently.

---

## Synthetic Audit Benchmark Results

On the included synthetic dataset (**216** CAPEX/OPEX line items totaling **$19,754,754.63** across multi-sheet workbooks and **10** technical PDFs / **20** indexed pages):

| Audit Status | Rows | Total USD | Action |
| :--- | ---: | ---: | :--- |
| `MATCHED_ACTIVE` | 130 | $13,175,316.18 | Approved active assets (8 rows flagged with missing ERP specs) |
| `EXCLUDED_STATUS` | 29 | $2,664,438.09 | Excluded (decommissioned / scrapped in Master ERP) |
| `QUARANTINE_UNDER_REVIEW` | 21 | $1,973,630.92 | Held pending engineering status review |
| `DUPLICATE_IN_SHEET` | 12 | $1,155,928.99 | Flagged duplicate TAGs within the same budget sheet |
| `NOT_FOUND_IN_MASTER` | 24 | $785,440.45 | Flagged ghost TAGs absent from Master ERP |
| **Total Requested** | **216** | **$19,754,754.63** | **$6,579,438.45** flagged or excluded |

---

## Dashboard Preview

### CAPEX/OPEX Deterministic Audit
![CAPEX/OPEX Audit Dashboard](docs/images/audit_dashboard.png)

### Page-Level Cited Technical RAG
![Technical RAG with Page-Level Citations](docs/images/rag_citations.png)

---

## Tech Stack

* **Data & Reconciliation:** Python 3.11+, DuckDB, Pandas, Pydantic v2, OpenPyXL
* **Document Indexing & RAG:** PyMuPDF (`pymupdf`), deterministic BM25 + exact TAG boosting
* **API Layer:** FastAPI, Uvicorn, HTTPX
* **Frontend:** Streamlit (consuming FastAPI via HTTP)
* **Quality & Testing:** `pytest` (15 unit & integration tests), `ruff`

---

## Project Structure

```text
assetguard-ai/
├── .streamlit/
│   └── config.toml                # Neutral light theme configuration
├── app/
│   └── streamlit_app.py           # Decoupled Streamlit audit & RAG dashboard
├── scripts/
│   └── generate_synthetic_data.py # Synthetic ERP, CAPEX/OPEX & PDF generator
├── src/assetguard/
│   ├── ingestion/                 # Excel ingestion & Pydantic validation
│   ├── reconciliation/            # Deterministic DuckDB SQL audit engine
│   ├── rag/
│   │   ├── indexer.py             # Page-level PDF parser & TAG extractor
│   │   └── retriever.py           # BM25 + TAG-boosted citation retriever
│   └── api/
│       └── main.py                # FastAPI service & OpenAPI schemas
├── tests/
│   ├── test_reconciliation.py     # TAG normalization & audit bucket tests
│   ├── test_rag.py                # Indexing, citations & no-evidence tests
│   └── test_api.py                # End-to-end FastAPI TestClient suite
└── pyproject.toml                 # Dependencies, pytest & Ruff configuration
```

---

## Quickstart

### 1. Clone and install

```bash
git clone [https://github.com/EmnArsz/assetguard-ai.git](https://github.com/EmnArsz/assetguard-ai.git)
cd assetguard-ai
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

### 2. Run the data & indexing pipeline

```bash
python -m assetguard.ingestion.loader
python -m assetguard.reconciliation.engine
python -m assetguard.rag.indexer
```

### 3. Start the API and Dashboard

Open two terminals with `.venv` activated:

**Terminal 1 — FastAPI backend (`http://127.0.0.1:8000/docs`):**
```bash
uvicorn assetguard.api.main:app --reload
```

**Terminal 2 — Streamlit dashboard (`http://localhost:8501`):**
```bash
streamlit run app/streamlit_app.py
```

---

## API Endpoints

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/health` | Service liveness and DuckDB readiness check |
| `GET` | `/audit/summary` | Financial KPIs and USD breakdown by `audit_status` |
| `GET` | `/audit/assets` | Paginated asset explorer with `audit_status`, `source_sheet`, `tag`, and `missing_specs_only` filters |
| `GET` | `/rag/query` | Page-level cited retrieval (`q`, `top_k`, optional `tag`) with `NO_EVIDENCE_FOUND` fallback |

---

## Testing & Linting

```bash
pytest -v
ruff check .
```
[![CI](https://github.com/EmnArsz/assetguard-ai/actions/workflows/ci.yml/badge.svg)](https://github.com/EmnArsz/assetguard-ai/actions/workflows/ci.yml)
