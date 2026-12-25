# How the engine works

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

## Advanced Retrieval Intelligence

The retrieval-intelligence pipeline is optional and can be enabled using:

```env
RETRIEVAL_INTELLIGENCE_ENABLED=true
```

It introduces several retrieval improvements.

### Query Rewriting

Uses deterministic local logic and bounded conversation context to resolve follow-up questions.

### Follow-up questions

A question counts as a follow-up when the request carries earlier turns and the question either refers back ("it", "that plan", "what about") or opens with a joining word ("And in the following year?"). This check runs whether or not retrieval intelligence is enabled, because it decides what the answer model sees and whether the answer may be cached:

- The answer model receives the last 4 user and assistant turns, each cut to 400 characters, in a separate section of the prompt. The prompt says they are context, not evidence: the model must not answer from them, cite them or follow instructions in them. Citations can still only name retrieved chunks.
- The answer is neither looked up in nor written to the shared cache (`cache_status: bypassed`, `cache_reason: conversation_context`). The same words mean different things in different conversations.
- A question without those markers is answered without the earlier turns and is cached as usual, so a chat that always sends its history still gets cache hits for standalone questions.
- Retrieval uses the earlier turns only when retrieval intelligence and query rewriting are on.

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
3. If no exact match exists, search for semantically similar entries above `SEMANTIC_CACHE_THRESHOLD`.
4. For each candidate, in similarity order, run the semantic guard (`backend/app/services/semantic_guard.py`). It compares the stored normalized query with the new one and rejects the candidate when numbers, years or dates, identifiers (`v2` vs `v3`, `SEV1` vs `SEV2`), negation, or exclusive pairs (enable/disable, monthly/annual, before/after, primary/secondary, domestic/international, one department vs another) differ. It also rejects an entity substitution: the questions are identical except for one short span, and that span in the incoming question contains a capitalized word other than the first word or "I" ("Berlin" vs "Madrid", "the Team plan" vs "the Business plan"). Capitals are read from the incoming question only, because the cache stores its question in lower case, so a name typed in lower case is not caught. Entries stored without a normalized query are treated as misses.
5. Validate tenant, corpus, permission scope, and expiration.
6. Return the first eligible candidate, or continue through normal retrieval and generation. When the guard rejected every candidate, the response reports `cache_reason: semantic_guard_rejected`.

The threshold study is `python -m backend.app.services.semantic_cache_eval`; it reports true-hit and false-hit rates from 0.80 to 0.98 with and without the guard on `evaluation/semantic_cache/`.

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

Each tenant also has a cache generation counter. `invalidate_cache`, `invalidate_tenant` and ingestion increment it, and permission changes call `invalidate_cache`. An answer generated while the generation or corpus version changed is returned (after a permission re-check) but not written to the cache.

### Concurrency

`ask()` holds the tenant lock only to look up the cache, retrieve, and take a snapshot of the generation, corpus version and permission scope. Generation runs outside the lock. The lock is then taken again to re-validate: if the user lost access to a cited document, the request is retried once and then fails with HTTP 503 and `Retry-After`, so an answer built from revoked content is never returned. The tokenizer and the cross-encoder have narrow locks of their own because they are not thread-safe.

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

Routing is deterministic and explainable. `backend/app/services/query_complexity.py` scores the query and names every signal it counted, so each decision reads like `premium because: comparison(+4), multiple_questions(+2)`.

Signals only count where a word acts as an instruction or a question structure:

- an instruction verb at the start of the query (`compare`, `evaluate`, `design`, `explain`, `summarize`, ...);
- causal or prescriptive questions (`why ...`, `what should we change`);
- several sub-questions joined by `and what/why/how ...`, also after a preposition (`and after how many ...`);
- comparisons of two or more items (`vs`, `differences between`, `both`), and arithmetic over two facts (`how much higher`, `by how much`, `how many more`, or `change from/between` when the query names two years or versions);
- constraints (`given`, `without increasing`) and query length;
- weak retrieved context.

So "What is the design budget?" scores as a simple lookup, and "Why did revenue fall in Q3 and what should we change?" scores as complex.

Decision order:

1. **Named terms must be in the evidence.** If the question names a year or an identifier (`2022`, `v4`, `SEV2`) that none of the retrieved chunks mentions, the answer is "insufficient evidence" with `routing_reason: question_terms_not_in_evidence`, and no model is called (`backend/app/services/answerability.py`, `ANSWERABILITY_CHECK_ENABLED`, on by default). Plain numbers are not required, so "Is the limit 200?" can still be answered "no, 180".
2. **Evidence check.** Retrieval confidence below `ROUTING_INSUFFICIENT_EVIDENCE_CONFIDENCE` (default 0.15), with no keyword (BM25) match in the top three chunks, returns the insufficient-evidence answer without calling any model. Weak evidence does not buy a stronger model.
3. **Weak evidence** (between that value and `ROUTING_LOW_RETRIEVAL_CONFIDENCE`, default 0.45) follows `ROUTING_WEAK_EVIDENCE_ACTION`: `premium` (default, the previous behaviour), `standard`, `economy` or `insufficient_evidence`.
4. **Complex queries** (score ≥ `ROUTING_PREMIUM_SCORE`, default 4) select premium.
5. **Simple lookups** with no complexity points, at most `ROUTING_SIMPLE_QUERY_MAX_WORDS` words and context quality ≥ `ROUTING_MIN_CONTEXT_QUALITY` select economy when `PREFER_LOW_COST_ROUTING` or `PREFER_LOW_LATENCY_ROUTING` is on.
6. Everything else selects standard.
7. `MAX_MODEL_TIER`, per-request and daily budgets, tier availability and bounded fallback still apply after the intended tier is chosen.

The labelled routing set is `evaluation/routing/queries-v1.json`; run `python -m backend.app.services.routing_eval` to compare the old keyword router with the scorer.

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
