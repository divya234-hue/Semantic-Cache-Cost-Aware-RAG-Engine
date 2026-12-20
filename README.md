# Semantic Cache & Cost-Aware RAG Engine

A local-first Retrieval-Augmented Generation (RAG) application that enables users to upload documents, ask questions grounded in their content, and reuse semantically similar answers through a tenant-aware semantic cache.

Built with **FastAPI, React, TypeScript, Qdrant, and Sentence Transformers**.

> **Project Status:** Learning and portfolio prototype for local development. Not production-ready or security-certified.

---

## Table of Contents

- [Overview](#overview)
- [Key Features](#key-features)
- [How It Works](#how-it-works)
- [System Architecture](#system-architecture)
- [Technology Stack](#technology-stack)
- [Getting Started](#getting-started)
- [API Reference](#api-reference)
- [Advanced Retrieval Intelligence](#advanced-retrieval-intelligence)
- [Background Ingestion](#background-ingestion)
- [Semantic Caching](#semantic-caching)
- [Model Routing and Cost Management](#model-routing-and-cost-management)
- [Evaluation Framework](#evaluation-framework)
- [Benchmark Results](#benchmark-results)
- [Roles and Permissions](#roles-and-permissions)
- [Configuration](#configuration)
- [Security Considerations](#security-considerations)
- [Testing](#testing)
- [Known Limitations](#known-limitations)
- [Roadmap](#roadmap)
- [License](#license)

---

## Overview

The Semantic Cache & Cost-Aware RAG Engine is designed to improve document-based question answering through intelligent retrieval, semantic caching, and deterministic model routing.

The application combines dense vector retrieval with BM25 keyword search, Reciprocal Rank Fusion (RRF), and optional cross-encoder reranking.

It also introduces tenant-aware authentication, document-level permissions, persistent background ingestion, and an isolated evaluation framework.

The system prioritizes local execution and supports optional external LLM providers.

## Key Features

- **Document-Based Question Answering:** Upload TXT, PDF, and DOCX documents and ask questions based on their content.
- **Hybrid Retrieval:** Combines dense vector search and BM25 keyword retrieval.
- **Semantic Answer Caching:** Reuses eligible answers based on semantic similarity, expiration, tenant, corpus, and permission scope.
- **Cost-Aware Model Routing:** Selects economy, standard, or premium models using deterministic routing policies.
- **Background Ingestion:** Supports persistent jobs, progress tracking, retries, and stale-job recovery.
- **Advanced Retrieval Intelligence:** Optional query rewriting, multi-query retrieval, adaptive retrieval depth, and contextual compression.
- **Tenant-Aware Authentication:** Includes authentication, tenant roles, and document-level permissions.
- **Citation Support:** Returns citations, retrieval scores, cache information, and routing metadata.
- **Evaluation Framework:** Measures retrieval quality, answer-related heuristics, latency, and cache behavior.
- **Workspace Dashboard:** Provides document management, chat, settings, readiness, cache statistics, and metrics.
- **Local-First Architecture:** Uses embedded Qdrant by default without requiring a separate vector database server.

---

## How It Works

1. Upload a document through the React dashboard.
2. The backend validates and stores the uploaded document.
3. The ingestion pipeline parses the document and splits it into overlapping chunks.
4. Sentence Transformers generate embeddings for the document chunks.
5. The embeddings are indexed in Qdrant.
6. When a question arrives, the system checks the semantic cache within the current tenant, corpus, and permission scope.
7. If no suitable cache entry exists, dense retrieval and BM25 keyword retrieval run with tenant, corpus-version, and document-permission filters.
8. Reciprocal Rank Fusion combines the ranked retrieval results. An optional local cross-encoder can rerank candidates.
9. A deterministic model router selects the appropriate economy, standard, or premium tier.
10. The configured answer provider generates a response using eligible retrieved passages.
11. The response includes citations, routing information, retrieval signals, and available usage metrics.
12. Eligible answers can be stored in the semantic cache for future reuse.

---

## System Architecture

```text
                  React + TypeScript
                         |
                         | API Requests
                         v
                  FastAPI Backend
                         |
       +-----------------+------------------+
       |                 |                  |
       v                 v                  v
 Authentication     Document          Background
 & Permissions      Processing         Ingestion
       |                 |                  |
       +-----------------+------------------+
                         |
                         v
                 Sentence Transformers
                         |
                         v
                    Qdrant
                         |
             +-----------+-----------+
             |                       |
             v                       v
        Dense Retrieval          Semantic Cache
             |
             v
        BM25 Retrieval
             |
             v
      Reciprocal Rank Fusion
             |
             v
      Optional Cross-Encoder
             |
             v
       Deterministic Router
             |
       +-----+------+------+
       |            |      |
       v            v      v
     Economy     Standard Premium
       |            |      |
       +------------+------+
                    |
                    v
              Answer Provider
                    |
                    v
             Answer + Citations
```

### Evaluation Architecture

Evaluation requests use a separate execution path and persistence store.

```text
Admin
  |
  v
Validated Local Dataset
  |
  v
Temporary Qdrant Corpus and Cache
  |
  v
Evaluation Metrics
  |
  v
Isolated SQLite Evaluation History
```

---

## Technology Stack

| Layer | Technology |
|---|---|
| Frontend | React, TypeScript, Vite |
| Backend API | FastAPI |
| Programming Language | Python |
| Embeddings | Sentence Transformers |
| Vector Database | Qdrant |
| Retrieval | Dense Retrieval, BM25, Reciprocal Rank Fusion |
| Reranking | Sentence Transformers Cross-Encoder |
| Semantic Cache | Qdrant |
| Authentication | Argon2, JWT Access Cookies, Refresh Sessions |
| Database | SQLite |
| Testing | pytest, Frontend Tests, Ruff |
| Development Tools | Git, GitHub, VS Code |

### Supported LLM Providers

- OpenAI
- Groq
- Google Gemini
- Ollama
- Local extractive answering through the mock provider

External providers are optional. Remote API credentials must remain on the backend.

---

## Getting Started

### Prerequisites

- Python 3.12+
- Node.js and npm compatible with the Vite version
- Git
- Internet access on the first run to download the embedding model

### 1. Clone the Repository

```powershell
git clone https://github.com/divya234-hue/Semantic-Cache-Cost-Aware-RAG-Engine.git

cd Semantic-Cache-Cost-Aware-RAG-Engine
```

### 2. Backend Setup

Create and activate a virtual environment.

```powershell
Copy-Item .env.example .env

py -3.12 -m venv .venv

.\.venv\Scripts\Activate.ps1
```

Install dependencies.

```powershell
python -m pip install --upgrade pip

python -m pip install -e ".[dev]"
```

### 3. Configure Authentication

Generate a secure secret key.

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Add the generated value to `.env`:

```env
AUTH_SECRET_KEY=your_generated_secret_key
```

Keep your `.env` file private. Never commit credentials or secret keys to GitHub.

### 4. Apply Database Migrations

```powershell
alembic upgrade head
```

### 5. Start the Backend

```powershell
uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

Backend API documentation:

http://127.0.0.1:8000/docs

### 6. Frontend Setup

Open another terminal.

```powershell
cd frontend

npm ci

npm run dev
```

Open the local URL printed by Vite, typically:

http://localhost:5173

Register to create a tenant and its initial ADMIN account, then sign in.

### 7. Try the Application

1. Upload a small TXT or parseable PDF document.
2. Wait for the ingestion process to complete.
3. Ask a question related to the uploaded document.
4. Review the answer and its citations.
5. Inspect retrieval scores, provider information, cache status, and metrics.
6. Ask a similar question again to check whether the request qualifies for a cache hit.

---

## API Reference

### Health and Authentication

| Method | Endpoint | Description |
|---|---|---|
| GET | `/health` | Liveness check |
| GET | `/ready` | Readiness and configuration check |
| POST | `/auth/register` | Register tenant and first ADMIN |
| POST | `/auth/login` | User login |
| POST | `/auth/refresh` | Rotate refresh session |
| POST | `/auth/logout` | Revoke current session |
| GET | `/auth/me` | Retrieve current profile and role |
| POST | `/auth/change-password` | Change password and revoke sessions |
| GET / POST | `/auth/users` | ADMIN: List or add tenant users |
| PATCH | `/auth/users/{user_id}/role` | ADMIN: Update user role |
| DELETE | `/auth/users/{user_id}` | ADMIN: Deactivate user |

### Document Management

| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/v1/documents` | List readable documents |
| POST | `/api/v1/documents/upload` | Upload document (ADMIN/EDITOR) |
| DELETE | `/api/v1/documents/{filename}` | Delete authorized document |
| GET / PUT | `/api/v1/documents/{filename}/permissions` | ADMIN: Manage document permissions |

### Ingestion

| Method | Endpoint | Description |
|---|---|---|
| POST | `/api/v1/ingest` | Synchronous indexing compatibility endpoint |
| POST | `/api/v1/ingestion-jobs` | Queue background indexing |
| GET | `/api/v1/ingestion-jobs` | List tenant ingestion jobs |
| GET | `/api/v1/ingestion-jobs/{job_id}` | Retrieve job status and progress |
| POST | `/api/v1/ingestion-jobs/{job_id}/retry` | Retry failed ingestion job |

### Question Answering and Cache

| Method | Endpoint | Description |
|---|---|---|
| POST | `/api/v1/ask` | Ask questions against permitted documents |
| GET | `/api/v1/metrics` | Retrieve tenant usage metrics |
| GET | `/api/v1/cache/stats` | Retrieve cache statistics |
| POST | `/api/v1/cache/invalidate` | Clear tenant cache |

### Settings and Routing

| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/v1/settings` | ADMIN: Application settings |
| GET | `/api/v1/routing/status` | ADMIN: Provider and tier readiness |

### Evaluation

| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/v1/evaluation/health` | Evaluator readiness |
| GET | `/api/v1/evaluation/datasets` | List available datasets |
| POST | `/api/v1/evaluation/run` | Execute evaluation |
| GET | `/api/v1/evaluation/results` | Retrieve evaluation history |
| GET | `/api/v1/evaluation/results/{run_id}` | Retrieve a specific evaluation |
| GET | `/api/v1/evaluation/metrics` | Aggregate evaluation metrics |
| GET | `/api/v1/evaluation/compare` | Compare two evaluation runs |

Unsafe cookie-authenticated requests require a CSRF token in `X-CSRF-Token`. The frontend client manages this automatically.

---

## Advanced Retrieval Intelligence

The retrieval-intelligence pipeline is optional and can be enabled using:

```env
RETRIEVAL_INTELLIGENCE_ENABLED=true
```

It introduces several retrieval improvements.

### Query Rewriting

Uses deterministic local logic and bounded conversation context to resolve follow-up questions.

### Multi-Query Retrieval

Generates a small set of focused query variants to improve retrieval coverage.

### Adaptive Top-K

Adjusts the initial retrieval depth based on query complexity.

### Contextual Compression

Compresses retrieved passages using sentence-level lexical relevance.

### Hybrid Retrieval and Fusion

Combines dense vector retrieval and BM25 keyword retrieval using Reciprocal Rank Fusion.

### Optional Reranking

Uses a local cross-encoder to rerank retrieval candidates.

### Configuration

Each retrieval stage can be controlled independently.

```env
QUERY_REWRITING_ENABLED=true
MULTI_QUERY_RETRIEVAL_ENABLED=true
ADAPTIVE_TOP_K_ENABLED=true
CONTEXTUAL_COMPRESSION_ENABLED=true

RETRIEVAL_MULTI_QUERY_MAX_QUERIES=3
```

The query count is bounded between 1 and 5.

Tenant, corpus-version, and allowed-document filters apply to every retrieval query. Fused results are permission-filtered again before reranking or compression.

The original follow-up question is preserved in the rewritten search text. Follow-up questions rewritten from conversation context bypass the semantic cache, because the same wording can mean different things in different conversations. All other questions are cached by their original text.

**Important limitations:**

- Query rewriting does not use an LLM.
- Contextual compression relies on lexical overlap and may remove useful paraphrased sentences.
- This pipeline is not a prompt-injection defense.

The React chat sends up to four preceding answered turns for follow-up resolution.

### Retrieval Comparison CLI

```powershell
python -m backend.app.services.evaluation_cli --dataset synthetic-rag-v1 --k 1 3 5 --compare-retrieval
```

The comparison measures:

- Precision@K
- Recall@K
- MRR
- nDCG
- Per-case retrieval latency
- Embedding input-token counts

Optional embedding pricing can be configured through:

```env
EMBEDDING_PRICE_PER_1M_TOKENS_USD=your_price
```

This provides an estimated embedding cost only. It does not represent actual provider billing or answer-generation costs.

---

## Background Ingestion

The application uses persistent, tenant-scoped ingestion jobs.

Supported upload formats:

- TXT
- PDF
- DOCX

### Job Lifecycle

```text
Pending
   |
   v
Processing
   |
   +------> Completed
   |
   +------> Failed
```

### Key Capabilities

- Persistent ingestion jobs.
- Progress tracking across parsing, chunking, embedding, and indexing.
- Bounded exponential retry delays.
- Recovery of expired processing jobs.
- Manual retry for failed jobs.
- Deterministic Qdrant chunk IDs.
- Tenant-scoped job ownership.
- Prevention of duplicate active jobs for the same document generation.

Each claim counts as an attempt. The default maximum is three attempts, with exponential retry delays capped at 60 seconds.

A worker heartbeat updates job timestamps. Startup and periodic recovery sweeps handle expired processing jobs.

Document generation is based on persisted paths, hashes, versions, and record update timestamps. Direct filesystem edits are not detected by this mechanism.

### Ingestion Limitations

- Each API process runs one in-process worker thread.
- This is not a distributed job queue.
- Database state and Qdrant writes are not one atomic transaction.
- A crash may temporarily leave old vector points until recovery and cleanup complete.
- Job retention is not implemented.
- SQLite and local embedded Qdrant have not been validated for multi-instance production workloads.

---

## Semantic Caching

The semantic cache reduces repeated answer generation by reusing eligible previous answers.

### Cache Lookup Process

1. Normalize the incoming query.
2. Check exact normalized-query matching.
3. If no exact match exists, perform semantic similarity lookup.
4. Validate tenant, corpus, permission scope, and expiration.
5. Return an eligible cached answer or continue through normal retrieval and generation.

### Cache Request

`POST /api/v1/ask` accepts:

```json
{
  "query": "What is retrieval augmented generation?",
  "top_k": 5,
  "bypass_cache": false
}
```

Set `bypass_cache` to `true` to skip both cache lookups and writes for that request.

### Cache Response Metadata

The response includes:

- `cache_hit`
- `cache_status`
- `cache_reason`
- `cache_similarity`

Possible cache statuses:

| Status | Meaning |
|---|---|
| `exact_hit` | Exact normalized-query match |
| `semantic_hit` | Similarity-based cache match |
| `miss` | No eligible cache entry |
| `invalidated` | Cache entry invalidated |
| `bypassed` | Cache skipped by request |

Additional routing metadata may include selected tier, provider, model, reason code, fallback status, request ID, latency, and usage/cost status.

Cache hits return `routing_status: not_required`.

### Cache Isolation and Freshness

Cache entries are scoped by:

- Tenant
- Permission scope
- Corpus version
- Top-K configuration
- TTL

Stored citations are checked against the caller's currently allowed document IDs before an answer is returned.

Answers without valid citations are not eligible for caching.

Corpus reindexing, document changes, and explicit invalidation prevent stale answers from being served.

### Cache Metrics

`GET /api/v1/cache/stats` reports:

- Exact hits
- Semantic hits
- Misses
- Invalidations
- Bypasses
- Cache hit rate
- Estimated savings

The hit rate uses cache-eligible requests as its denominator. Bypassed and invalidated requests are excluded.

`estimated_savings_usd` is calculated only from recorded configured-price estimates. It is not actual provider billing or verified financial savings.

Request logs use a hashed tenant fingerprint and decision reason rather than storing query text.

---

## Model Routing and Cost Management

The model router selects an appropriate model tier using deterministic rules.

### Routing Tiers

| Tier | Purpose |
|---|---|
| Economy | Lower-cost or low-latency requests |
| Standard | General RAG requests |
| Premium | Complex reasoning and low-confidence retrieval |

### Routing Policy

1. Low retrieval confidence or explicit comparison/reasoning tasks select premium, subject to availability and the configured maximum tier.
2. Explicit reasoning or complex-query cues select premium.
3. Direct factual lookups with sufficiently strong retrieved context may select economy when low-cost or low-latency preferences are enabled.
4. Other RAG requests select standard.
5. If the intended tier is unavailable, the router descends through eligible tiers.
6. Provider errors, timeouts, and rate limits may trigger bounded fallback when enabled.

### Supported Providers

- OpenAI
- Groq
- Google Gemini
- Ollama
- Local extractive answering

Ollama availability is confirmed when a generation request is attempted.

### Cost Estimation

Configure provider pricing through:

```env
MODEL_PRICING_USD_PER_1M={"openai:gpt-4o-mini":{"input":0.15,"output":0.60}}
```

The system estimates cost using provider-reported input/output token counts and configured pricing.

If usage or pricing is unavailable, cost is reported as unknown rather than assuming zero.

### Budget Controls

Optional controls include:

```env
PER_REQUEST_BUDGET_USD=your_budget
DAILY_BUDGET_USD=your_daily_budget
```

Daily budget reservations use SQLite transactions and are scoped by tenant and UTC date.

Preflight token estimates are character-based approximations used for routing decisions. They are not actual usage reports.

Provider timeout and retry settings:

```env
PROVIDER_TIMEOUT_SECONDS=30
PROVIDER_RETRY_COUNT=2
```

The values above are examples; use the defaults and constraints documented in `.env.example` when configuring the application.

---

## Evaluation Framework

The project includes an admin-only evaluation dashboard, API, and offline CLI.

### Evaluation Isolation

Evaluation runs use:

- Validated local datasets.
- Temporary Qdrant indexes.
- Separate temporary cache.
- Separate SQLite evaluation history.
- Tenant-scoped result storage.

Evaluation does not read tenant documents, use the live cache, or write results into the regular request-metrics database.

Only one API evaluation runs at a time per API process.

### Synthetic Dataset

The repository includes:

```text
evaluation/
└── datasets/
    └── synthetic-rag-v1.json
```

The starter dataset contains:

- 20 synthetic questions.
- 4 synthetic documents.
- Optional expected answers and keywords.
- Relevant document or chunk identifiers.

Dataset files are validated for size, case count, identifiers, duplicate IDs, and document references.

JSON and JSONL formats are supported.

### Running an Evaluation

```powershell
python -m backend.app.services.evaluation_cli --dataset synthetic-rag-v1 --k 1 3 5
```

The offline CLI:

- Runs only explicitly marked synthetic datasets.
- Uses a deterministic local hash embedder.
- Uses the local extractive answerer.
- Requires no API key or model download.
- Writes JSON and Markdown reports to `data/evaluation-reports` by default.

The API runner uses the configured embedding model.

External provider calls are disabled by default. Enabling them requires:

```env
EVALUATION_ALLOW_PROVIDER_CALLS=true
EVALUATION_MAX_ESTIMATED_COST_USD=your_limit
```

### Evaluation Metrics

| Metric | Purpose |
|---|---|
| Precision@K | Relevant retrieved results among top-K results |
| Recall@K | Coverage of relevant results |
| Hit@K | Whether a relevant result appears in top-K |
| MRR | Mean Reciprocal Rank |
| nDCG | Normalized Discounted Cumulative Gain |
| Citation Precision | Citation IDs present in retrieved IDs |
| Exact Match | Normalized answer comparison |
| Token Jaccard | Token overlap heuristic |
| Keyword Coverage | Expected keyword coverage heuristic |
| Source Token Coverage | Source-token overlap heuristic |
| Latency | Measured wall-clock execution time |

Answer keyword coverage, exact match, token Jaccard, and source-token coverage are heuristics. They do not establish factual correctness, faithfulness, or groundedness.

Citation precision checks whether citation identifiers appear in retrieved results. It does not validate citation semantics.

Actual provider usage is included only when returned by the provider. Cost remains unknown when usage or pricing is missing. Actual billing is always unknown because provider invoices are unavailable.

---

## Benchmark Results

The following results were measured using the included synthetic dataset. They are reproducibility checks, not representative production-quality claims.

### 1. Verified Starter Benchmark

Run ID:

`5581ea4e-a25b-4870-88db-e87e7659fef1`

**Execution details:**

- 20/20 cases completed.
- Four-document synthetic corpus.
- Deterministic demo hash embedder.
- Local extractive answerer.
- External provider calls disabled.

| Metric | Result |
|---|---:|
| Precision@1 | 1.000 |
| Recall@1 | 1.000 |
| Hit@1 | 1.000 |
| MRR@1 | 1.000 |
| Precision@3 | 0.333 |
| Recall@3 | 1.000 |
| Hit@3 | 1.000 |
| MRR@3 | 1.000 |
| Precision@5 | 0.200 |
| Recall@5 | 1.000 |
| Hit@5 | 1.000 |
| MRR@5 | 1.000 |
| Citation Precision | 1.000 |
| Heuristic Keyword Coverage | 1.000 |
| Exact Answer Match | 0.150 |
| Heuristic Token Jaccard | 0.495 |
| Heuristic Source-Token Coverage | 1.000 |
| Mean Request Latency | 10.745 ms |
| P95 Request Latency | 12.248 ms |
| Exact Cache Replays | 20 |
| Answer Generations Avoided | 20 |

**Cost Results**

| Metric | Result |
|---|---|
| Estimated Cost | Unknown |
| Actual Cost | Unknown |
| Estimated Cache Savings | Unknown |

Cost and savings remain unknown because this offline execution had no provider-reported token usage or configured pricing.

Reports:

- [JSON Benchmark Report](evaluation/reports/5581ea4e-a25b-4870-88db-e87e7659fef1.json)
- [Markdown Benchmark Report](evaluation/reports/5581ea4e-a25b-4870-88db-e87e7659fef1.md)

### 2. Baseline vs. Retrieval Intelligence

Run ID:

`fa6783c4-dcab-4355-aaa9-daaedb8a978e`

The comparison used the same 20-case, four-document synthetic dataset.

**Execution details:**

- Deterministic demo hash embedder.
- Local extractive answerer.
- No reranker.
- No external provider.
- Same dataset and relevance labels.

| Metric | Baseline | Intelligence |
|---|---:|---:|
| Precision@1 | 1.000 | 1.000 |
| Recall@1 | 1.000 | 1.000 |
| Precision@3 | 0.333 | 0.333 |
| Recall@3 | 1.000 | 1.000 |
| Precision@5 | 0.200 | 0.200 |
| Recall@5 | 1.000 | 1.000 |
| MRR@5 | 1.000 | 1.000 |
| nDCG@5 | 1.000 | 1.000 |
| Mean Retrieval Latency | 1.672 ms | 4.137 ms |
| P95 Retrieval Latency | 2.042 ms | 5.210 ms |
| Embedding Input Tokens | 123 | 320 |

**Observations**

- Retrieval metrics remained unchanged.
- The intelligence pipeline was slower on this dataset.
- It used 197 additional embedding input tokens.
- Embedding pricing was not configured.
- Provider billing and answer-generation costs were excluded.

This result is a neutral benchmark observation, not evidence of general retrieval improvements.

Reports:

- [JSON Comparison Report](evaluation/reports/fa6783c4-dcab-4355-aaa9-daaedb8a978e.json)
- [Markdown Comparison Report](evaluation/reports/fa6783c4-dcab-4355-aaa9-daaedb8a978e.md)

---

## Roles and Permissions

The application implements three tenant roles.

| Capability | ADMIN | EDITOR | VIEWER |
|---|:---:|:---:|:---:|
| Manage users and roles | Yes | No | No |
| Manage document grants | Yes | No | No |
| Read all tenant documents | Yes | No | No |
| Read owned/granted documents | Yes | Yes | Yes |
| Upload documents | Yes | Yes | No |
| Edit/delete authorized documents | Yes | Yes | No |
| Query permitted documents | Yes | Yes | Yes |
| Run evaluations | Yes | No | No |
| View evaluation history | Yes | No | No |
| View tenant settings | Yes | No | No |

Document permissions are tenant-scoped.

Retrieval and semantic-cache operations are constrained by the user's allowed document scope.

---

## Configuration

Use `.env.example` as the primary configuration reference.

| Variable | Purpose |
|---|---|
| `APP_ENV` | Application environment |
| `CORPUS_DIR` | Document storage directory |
| `CHUNK_SIZE` | Document chunk size |
| `CHUNK_OVERLAP` | Chunk overlap |
| `RETRIEVAL_CANDIDATE_MULTIPLIER` | Retrieval candidate pool size |
| `RRF_RANK_CONSTANT` | Reciprocal Rank Fusion configuration |
| `RETRIEVAL_INTELLIGENCE_ENABLED` | Master retrieval-intelligence switch |
| `QUERY_REWRITING_ENABLED` | Enable query rewriting |
| `MULTI_QUERY_RETRIEVAL_ENABLED` | Enable multi-query retrieval |
| `ADAPTIVE_TOP_K_ENABLED` | Enable adaptive retrieval depth |
| `CONTEXTUAL_COMPRESSION_ENABLED` | Enable contextual compression |
| `RETRIEVAL_MULTI_QUERY_MAX_QUERIES` | Maximum search query count |
| `EMBEDDING_PRICE_PER_1M_TOKENS_USD` | Estimated embedding cost |
| `RERANKER_ENABLED` | Enable cross-encoder reranking |
| `RERANKER_MODEL_NAME` | Reranker model |
| `EMBEDDING_MODEL_NAME` | Embedding model |
| `EMBEDDING_DEVICE` | Embedding execution device |
| `QDRANT_USE_LOCAL_STORAGE` | Enable local Qdrant |
| `QDRANT_LOCAL_PATH` | Local Qdrant storage path |
| `QDRANT_URL` | Remote Qdrant URL |
| `QDRANT_API_KEY` | Remote Qdrant API key |
| `SEMANTIC_CACHE_ENABLED` | Enable semantic caching |
| `SEMANTIC_CACHE_THRESHOLD` | Similarity threshold |
| `SEMANTIC_CACHE_TTL_SECONDS` | Cache expiration |
| `LLM_PROVIDER` | Selected answer provider |
| `OPENAI_API_KEY` | OpenAI credentials |
| `GROQ_API_KEY` | Groq credentials |
| `GEMINI_API_KEY` | Gemini credentials |
| `OLLAMA_BASE_URL` | Ollama endpoint |
| `ROUTING_ENABLED` | Enable model routing |
| `ROUTING_ECONOMY_ENABLED` | Economy tier toggle |
| `ROUTING_STANDARD_ENABLED` | Standard tier toggle |
| `ROUTING_PREMIUM_ENABLED` | Premium tier toggle |
| `ECONOMY_PROVIDER` | Economy provider |
| `STANDARD_PROVIDER` | Standard provider |
| `PREMIUM_PROVIDER` | Premium provider |
| `MAX_MODEL_TIER` | Maximum permitted model tier |
| `PREFER_LOW_COST_ROUTING` | Prefer lower-cost routing |
| `PREFER_LOW_LATENCY_ROUTING` | Prefer lower-latency routing |
| `ROUTING_LOW_RETRIEVAL_CONFIDENCE` | Low-confidence routing threshold |
| `ROUTING_MIN_CONTEXT_QUALITY` | Minimum context-quality threshold |
| `FALLBACK_PROVIDER` | Fallback provider |
| `FALLBACK_MODEL_NAME` | Fallback model |
| `ROUTING_FALLBACK_ENABLED` | Enable bounded fallback |
| `ROUTING_MAX_FALLBACK_ATTEMPTS` | Maximum fallback attempts |
| `PROVIDER_TIMEOUT_SECONDS` | Provider timeout |
| `PROVIDER_RETRY_COUNT` | Provider retry count |
| `MODEL_PRICING_USD_PER_1M` | Provider/model pricing configuration |
| `PER_REQUEST_BUDGET_USD` | Per-request estimated budget |
| `DAILY_BUDGET_USD` | Daily estimated budget |
| `AUTHENTICATION_REQUIRED` | Authentication requirement |
| `AUTH_SECRET_KEY` | Authentication signing secret |
| `AUTH_ACCESS_TOKEN_TTL_MINUTES` | Access-token lifetime |
| `AUTH_REFRESH_TOKEN_TTL_DAYS` | Refresh-session lifetime |
| `CORS_ALLOWED_ORIGINS` | Allowed browser origins |
| `MAX_DOCUMENT_BYTES` | Maximum upload size |
| `RATE_LIMIT_REQUESTS_PER_MINUTE` | Per-process rate limit |
| `DATABASE_URL` | Application database |
| `MAX_METRIC_RECORDS` | Metrics record limit |
| `EVALUATION_DATABASE_URL` | Evaluation history database |
| `EVALUATION_DATASET_DIR` | Benchmark dataset directory |
| `EVALUATION_MAX_DATASET_BYTES` | Maximum dataset size |
| `EVALUATION_MAX_CASES` | Maximum evaluation cases |
| `EVALUATION_RETENTION_RUNS` | Evaluation history retention |
| `EVALUATION_ALLOW_PROVIDER_CALLS` | Enable external evaluation provider calls |
| `EVALUATION_MAX_ESTIMATED_COST_USD` | Evaluation estimated-cost limit |

See `.env.example` for all available options and configuration constraints.

---

## Security Considerations

- Store secrets in environment variables or a dedicated secret manager.
- Never commit `.env` files or API credentials.
- Use HTTPS and secure origins for production deployments.
- Configure remote Qdrant with HTTPS and API-key protection.
- Do not share local embedded Qdrant storage between server processes.
- Uploaded documents have format validation and size limits.
- Antivirus scanning is not implemented.
- OCR for scanned PDFs is not implemented.
- External answer providers receive questions and retrieved document excerpts.
- Review provider data policies before enabling external integrations.
- Authentication and tenant isolation are not substitutes for a formal security audit.

---

## Testing

### Backend Tests

Run from the repository root.

```powershell
python -m pytest

ruff check backend tests

python -m compileall -q backend tests

python -m backend.app.services.evaluation_cli --dataset synthetic-rag-v1 --k 1 3 5
```

### Frontend Tests

Run from the frontend directory.

```powershell
npm ci

npm test

npm run lint

npm run build
```

Automated provider tests use mocked provider responses. They do not verify live credentials, provider availability, billing, or model quality.

---

## Known Limitations

The project is currently a learning and portfolio prototype.

### Infrastructure

- No independent security audit or penetration testing.
- No deployment load or resilience validation.
- SQLite is currently used; PostgreSQL support is not implemented.
- Local embedded Qdrant is intended for single-process development.
- No distributed analytics.
- No Docker or Docker Compose deployment files.
- No centralized monitoring.
- No automated backups or disaster-recovery configuration.

### Authentication and Security

- No SSO/OIDC integration.
- No MFA.
- No email verification.
- No password-reset workflow.
- No signing-key rotation.
- No enterprise identity lifecycle management.
- Audit events are not exported to a centralized SIEM.
- Rate limiting is process-local.
- Public registration creates a new tenant rather than joining an existing tenant.

### Retrieval and Model Quality

- Retrieval results do not guarantee factual correctness.
- Extractive answers may not fully capture complex context.
- Provider confidence and cache similarity are not guarantees of answer quality.
- Model routing uses deterministic query cues and retrieval scores rather than a learned complexity classifier.
- Budget preflight token estimates are approximate.
- BM25 currently scores the tenant- and permission-filtered Qdrant corpus by scrolling stored chunk payloads. Large corpora would benefit from a persistent lexical index.
- Cross-encoder reranking is disabled by default and requires the configured model to be available locally or downloadable.
- Legacy vector data may require re-indexing.
- No automatic migration for legacy vector data is implemented.



---

**Built as an exploration of Retrieval-Augmented Generation, semantic caching, hybrid retrieval, multi-tenant access control, and cost-aware AI engineering.**
