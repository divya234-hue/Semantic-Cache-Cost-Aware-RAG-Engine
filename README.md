# Semantic Cache & Cost-Aware RAG Engine

A local-first Retrieval-Augmented Generation (RAG) application that lets users upload documents, ask questions grounded in their content, and reuse semantically similar answers through a tenant-aware cache. Built with **FastAPI**, **React + TypeScript**, **Qdrant**, and **Sentence Transformers**.

> **Status:** Learning and portfolio prototype for local development. It is not production-ready or security-certified.
## Highlights

- **Document-based Q&A:** Upload UTF-8 TXT, parseable PDF, and DOCX documents, chunk them, embed them, and retrieve relevant passages.
- **Background ingestion:** Durable tenant-scoped jobs expose progress, retry transient failures with bounded exponential backoff, recover stale processing jobs on startup, and support manual retry.
- **Semantic answer cache:** Reuses eligible previous answers based on similarity, expiry, tenant/corpus context, and permission scope.
- **Cost-aware provider routing:** Local extractive answering by default, with optional provider adapters and confidence-based escalation.
- **Citations & retrieval signals:** Responses include status, citations, retrieval scores, and cache information.
- **Tenant-aware access control:** Built-in authentication, tenant roles, document grants, and scoped retrieval/cache operations.
- **Workspace dashboard:** React UI for chat, document management, settings, readiness, cache and metrics.
- **Local-first setup:** Embedded Qdrant is used by default; no separate Qdrant server is needed for local development.



## How it works

1. Upload a document.
3. The app parses the file and splits it into overlapping chunks.
4. Sentence Transformers generate embeddings; chunks are indexed in Qdrant.
5. When a question arrives, the app checks the semantic cache within the current tenant/corpus/permission scope.
6. If no suitable cache entry is found, dense vector and BM25 keyword retrieval run with tenant, corpus-version, and allowed-document filters. Reciprocal Rank Fusion combines the ranked lists; an optional local cross-encoder can rerank the candidates.
7. A deterministic router chooses the economy, standard, or premium model from
   task/query intent and retrieval confidence; it falls back within the
   configured maximum tier if a provider is unavailable or fails.
8. The answer provider generates an answer from eligible passages and returns citations.
9. The answer, citations, routing metadata, and known usage metrics are
   returned; eligible answers can be cached.

## Architecture

```text
React + TypeScript (Vite)
        |
        | /api, /auth, /health, /ready
        v
FastAPI backend
  ├── Authentication, sessions, tenant roles & document permissions
  ├── Validated TXT/PDF/DOCX documents, per-document content hashes and versions
  ├── Persistent tenant-scoped ingestion jobs and background processing
  ├── Sentence Transformers embeddings
  ├── Qdrant dense retrieval + BM25 / reciprocal-rank fusion
  ├── Optional local cross-encoder reranker
  ├── Qdrant semantic cache
  ├── Deterministic economy/standard/premium model router and bounded fallback
  ├── Local extractive answerer / optional OpenAI, Groq, Gemini, Ollama adapters
  └── SQLite bounded request metrics

Evaluation requests use a separate path and persistence store:

```text
Admin → validated local dataset → temporary Qdrant corpus/cache → measured metrics
                                      └── isolated SQLite evaluation history
```
```

## Tech stack

| Layer | Technology |
|---|---|
| Frontend | React, TypeScript, Vite |
| API | FastAPI |
| Embeddings | Sentence Transformers |
| Vector database | Qdrant (embedded/local or remote) |
| Cache | Semantic cache stored in Qdrant |
| Authentication | Argon2 password hashing, JWT access cookies, rotating refresh sessions |
| Database | SQLite for auth, ingestion jobs, bounded metrics, and evaluation history |
| Tests | pytest, frontend tests, Ruff |

## Getting started (Windows / PowerShell)

### Prerequisites

- Python 3.12+
- Node.js and npm compatible with the Vite version
- Internet access on first run to download the embedding model

### 1. Backend setup

From the repository root:

```powershell
Copy-Item .env.example .env
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

Generate a secret key:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Set the generated value as `AUTH_SECRET_KEY` in your local `.env` file. Keep that file private and never commit it.

Apply the database migration:

```powershell
alembic upgrade head
```

Start the API server on loopback:

```powershell
uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

### 2. Frontend setup

Open another terminal:

```powershell
cd frontend
npm ci
npm run dev
```

Open the local URL printed by Vite (typically http://localhost:5173). Register to create a tenant and its initial ADMIN account, then sign in.

### 3. Try it

1. Upload a small TXT or parseable PDF from the Documents view.
2. Let ingestion finish.
3. Ask a question that can be answered from the uploaded document.
4. Review the response, citations, retrieval scores, provider, cache status, and metrics.
5. Ask a similar question again to see whether it qualifies for a cache hit.

API documentation is available at http://127.0.0.1:8000/docs while the backend is running.

## API overview

| Method | Endpoint | Description |
|---|---|---|
| GET | `/health` | Liveness check |
| GET | `/ready` | Readiness/configuration check |
| POST | `/auth/register` | Register tenant and first ADMIN user |
| POST | `/auth/login` | Sign in |
| POST | `/auth/refresh` | Rotate refresh session |
| POST | `/auth/logout` | Revoke current session |
| GET | `/auth/me` | Current profile and role |
| POST | `/auth/change-password` | Change password and revoke sessions |
| GET / POST | `/auth/users` | ADMIN: list/add tenant users |
| PATCH | `/auth/users/{user_id}/role` | ADMIN: change user role |
| DELETE | `/auth/users/{user_id}` | ADMIN: deactivate user |
| GET | `/api/v1/documents` | List readable documents |
| POST | `/api/v1/documents/upload` | Upload document (ADMIN/EDITOR) |
| DELETE | `/api/v1/documents/{filename}` | Delete authorized document |
| GET / PUT | `/api/v1/documents/{filename}/permissions` | ADMIN: read/update document grants |
| POST | `/api/v1/ingest` | Synchronously index tenant documents (compatibility endpoint) |
| POST | `/api/v1/ingestion-jobs` | Queue background indexing (ADMIN/EDITOR) |
| GET | `/api/v1/ingestion-jobs` | List recent tenant-scoped ingestion jobs |
| GET | `/api/v1/ingestion-jobs/{job_id}` | Get tenant-scoped job status and progress |
| POST | `/api/v1/ingestion-jobs/{job_id}/retry` | Retry a failed tenant-owned job (ADMIN/EDITOR) |
| POST | `/api/v1/ask` | Ask a question against permitted documents |
| GET | `/api/v1/metrics` | Tenant-scoped usage metrics |
| GET | `/api/v1/settings` | ADMIN: application settings |
| GET | `/api/v1/cache/stats` | Cache statistics |
| POST | `/api/v1/cache/invalidate` | Clear tenant cache |
| GET | `/api/v1/routing/status` | ADMIN: configured tier/provider readiness, no credentials |
| GET | `/api/v1/evaluation/health` | ADMIN: evaluator availability and safe limits |
| GET | `/api/v1/evaluation/datasets` | ADMIN: list validated local benchmark datasets |
| POST | `/api/v1/evaluation/run` | ADMIN: run an isolated dataset evaluation |
| GET | `/api/v1/evaluation/results` | ADMIN: tenant-scoped evaluation history |
| GET | `/api/v1/evaluation/results/{run_id}` | ADMIN: one tenant-owned result |
| GET | `/api/v1/evaluation/metrics` | ADMIN: aggregate run/case counts |
| GET | `/api/v1/evaluation/compare?left_run_id=…&right_run_id=…` | ADMIN: compare runs and configuration warnings |

Unsafe cookie-authenticated requests require the CSRF token in `X-CSRF-Token`; the frontend client manages this.

### Cache request and decision metadata

`POST /api/v1/ask` accepts `{"query":"...","top_k":5,"bypass_cache":false}`.
Set `bypass_cache` to `true` to skip both cache lookups and writes for that
request. Responses keep the compatible `cache_hit` boolean and include
`cache_status` (`exact_hit`, `semantic_hit`, `miss`, `invalidated`, or
`bypassed`), a non-sensitive `cache_reason`, and `cache_similarity` for
semantic hits. Exact normalized-query matching is checked before embedding;
semantic lookup follows only after an exact miss.

The ask request also accepts `task_type` (`rag`, `lookup`, `summary`,
`compare`, or `reasoning`). The response preserves the existing `provider`,
`model`, and `route` fields and adds optional selected tier/provider/model,
reason code, fallback status, request ID, response/generation latency, and usage/cost
status. Cache hits return `routing_status: not_required`; bypassed cache
requests still run normal model routing.

### Advanced retrieval intelligence

The retrieval-intelligence pipeline is opt-in. Set
`RETRIEVAL_INTELLIGENCE_ENABLED=true` to enable it for normal `/api/v1/ask`
requests. It applies deterministic, local follow-up query rewriting using
bounded conversation context, creates a small set of focused query variants,
fuses dense and BM25 result lists with Reciprocal Rank Fusion, adjusts initial
retrieval depth using query complexity, and optionally compresses passages by
sentence-level lexical relevance. The original follow-up question remains in
the rewritten search text. The semantic cache continues to use the original
question.

Each stage is independently configurable with
`QUERY_REWRITING_ENABLED`, `MULTI_QUERY_RETRIEVAL_ENABLED`,
`ADAPTIVE_TOP_K_ENABLED`, and `CONTEXTUAL_COMPRESSION_ENABLED`;
`RETRIEVAL_MULTI_QUERY_MAX_QUERIES` bounds query count (1–5). Existing
tenant, corpus-version, and allowed-document filters apply to every query;
the fused results are permission-filtered again before reranking or
compression. Compression preserves chunk/document IDs for citations but uses
lexical overlap, so it may remove useful paraphrased sentences. This pipeline
does not call an LLM to rewrite queries and is not a prompt-injection defense.

The React chat sends up to four preceding answered turns for follow-up
resolution. The evaluation UI offers an explicit baseline-vs-intelligence
comparison. The offline CLI can run the same retrieval-only comparison:

```powershell
python -m backend.app.services.evaluation_cli --dataset synthetic-rag-v1 --k 1 3 5 --compare-retrieval
```

Comparison executes both pipelines against the same temporary dataset index,
reranker configuration, tenant, document scope, and relevance labels. It
reports measured Precision@K, Recall@K, MRR, nDCG, per-case wall-clock
retrieval latency, and embedding input-token counts. Optional
`EMBEDDING_PRICE_PER_1M_TOKENS_USD` produces an explicitly estimated cost from
those counts; without it, embedding cost is unpriced. This is not provider
billing and excludes answer-generation cost. Results depend on the dataset and
local machine; synthetic benchmark results are not representative quality
claims.

Uploads accept `.txt`, `.pdf`, and `.docx`; the upload response confirms that
the original file is stored, while the React client queues a separate ingestion
job and polls its `pending`, `processing`, `completed`, or `failed` state.
Progress covers parsing, chunking, embedding, and indexing. A failed job stores
a non-sensitive error code and can be retried by an editor or admin.

### Ingestion worker lifecycle and limitations

Jobs are persisted in the configured application database. A conditional
database update claims a due pending job, increments its attempt count, and
assigns a fresh lease. Heartbeats and progress updates are accepted only from
the current lease owner; completion, retry, and recovery transitions are also
conditional on that ownership. A partial unique index allows at most one
pending or processing job per tenant. Repeated requests for the same document
generation return the active job instead of creating duplicate work.

If a document upload or deletion changes the tenant's recorded document
generation while a job is processing, the active job is marked for one
follow-up pass. This prevents a completed pass over an older snapshot from
being the final indexed state. Document generation is based on persisted document paths, content hashes,
versions, and record update timestamps; edits made directly in the filesystem
are not detected by this check.

Each claim counts as an attempt. Failures are retried up to the job's
`max_attempts` (three by default) with exponential delay capped at 60 seconds;
exhausted jobs become `failed` and require an editor/admin retry. A worker
heartbeat updates the job timestamp. Startup and periodic recovery sweeps
return expired processing jobs to pending with the same bounded retry policy,
or fail them when the retry limit is exhausted.

Qdrant chunk IDs are deterministic, so replaying a corpus upsert does not
duplicate points. New points carry an indexing timestamp; after a process
restart, the latest indexed generation is selected if cleanup of an older
generation was interrupted. Successful replay removes points from older
generations. The database job state and Qdrant writes are not one transaction:
a crash can leave old points physically present until recovery/retry completes
cleanup, and this design does not provide transactional visibility for a
partially completed remote Qdrant write.

Each API process runs one in-process worker thread. Database claims and the
active-job constraint coordinate competing workers, but this is not a
distributed queue, and SQLite/local embedded Qdrant are not validated for
multi-instance production load. Job retention is not implemented. Use a
shared, supported database and remote Qdrant only after workload-specific
concurrency, crash-recovery, and backup testing; this prototype is not
production-ready.

Both paths are scoped by tenant, permission scope, corpus version, and
`top_k`. Stored citations are checked against the caller's current allowed
document IDs before an answer is returned. An answer with no valid citations
is not cacheable. TTL is enforced on both paths, and corpus reindexing,
document changes, or explicit invalidation prevent stale answers from being
served.

`GET /api/v1/cache/stats` reports exact/semantic hits, misses, invalidations,
bypasses, and a hit rate over cache-eligible requests (bypasses and
invalidated requests are excluded from the denominator). `estimated_savings_usd`
is derived only from a cached answer's recorded configured-price estimate; it
is not actual provider billing or a measured invoice saving. Missing or
invalid cost metadata contributes zero. Request logs include a hashed tenant
fingerprint and decision reason, never the query text.

The Phase 3 cache tests cover tenant and permission isolation, corpus-version
freshness, TTL, semantic thresholds, exact and semantic hits, bypass, cache
misses, invalidation, and persisted decision statistics.

### Model routing and cost reporting

The deterministic router applies this policy in order:

1. Low retrieval confidence or an explicit compare/reasoning task selects
   premium (subject to availability and `MAX_MODEL_TIER`).
2. Explicit reasoning/complex query cues select premium.
3. Direct fact lookup with sufficiently strong retrieved context selects
   economy when low-cost or low-latency preference is enabled.
4. Other RAG requests select standard.
5. If the intended tier is unavailable, the router descends through eligible
   tiers. Provider errors, timeouts, and rate limits may trigger the bounded
   fallback chain when `ROUTING_FALLBACK_ENABLED` is on.

Routing reasons are non-sensitive codes; query text and prompts are not written
to routing logs. `GET /api/v1/routing/status` is admin-only and reports model
identifiers, enabled state, and static provider readiness without secrets.
OpenAI, Groq, Gemini, and Ollama adapters are supported; `mock` uses the local
extractive provider. Remote API keys are server-side environment variables.
Ollama reachability is only known when a generation request is attempted.

Set tier provider/model variables to match real provider model identifiers.
`MODEL_PRICING_USD_PER_1M` accepts a JSON map keyed by `provider:model`, with
both `input` and `output` USD-per-million-token rates, for example:

```text
MODEL_PRICING_USD_PER_1M={"openai:gpt-4o-mini":{"input":0.15,"output":0.60}}
```

Costs are estimates calculated from provider-reported input/output token
counts and the configured prices; adapters do not report actual invoice
charges. If usage or pricing is unavailable, the API reports it as unknown
rather than assuming tokens or a zero price. Preflight budget estimates use a
rough character-based input-token estimate plus the configured output-token
allowance and are only for routing decisions, not usage reporting. Per-request
and daily budgets require pricing to be configured; daily reservations use
SQLite transactions and are scoped by tenant and UTC date. The daily budget is
an estimate, not a billing ledger. Provider timeout and retry count are shared
settings (`PROVIDER_TIMEOUT_SECONDS`, `PROVIDER_RETRY_COUNT`).

### Evaluation framework

The admin-only evaluation dashboard and API run only datasets configured in
`EVALUATION_DATASET_DIR`. The runner creates a temporary local Qdrant index and
cache seeded only from dataset documents; it does not read tenant documents,
use the live cache, or write evaluation results to the regular request-metrics
database. Run history is persisted separately in
`EVALUATION_DATABASE_URL`, scoped by tenant, and bounded by
`EVALUATION_RETENTION_RUNS`. Only one API evaluation runs at a time per API
process.

The included `evaluation/datasets/synthetic-rag-v1.json` is a synthetic,
20-question starter dataset. Dataset files are validated for size, case
count, identifier, duplicate IDs, and document references. A dataset contains
documents and cases with optional expected answers/keywords and relevant
document or chunk IDs. JSON and JSONL formats are accepted. For example:

```powershell
python -m backend.app.services.evaluation_cli --dataset synthetic-rag-v1 --k 1 3 5
```

The offline CLI is restricted to datasets explicitly marked synthetic and
uses a deterministic local hash embedder plus the local extractive answerer;
it requires no model download, API key, or network access. It writes one JSON
and one Markdown report per execution to `data/evaluation-reports` by default.
The API runner uses the configured embedding model. External provider calls
remain disabled by default; enabling `EVALUATION_ALLOW_PROVIDER_CALLS` requires
an explicit `EVALUATION_MAX_ESTIMATED_COST_USD` cap for each run. Calls may
still fail due to provider availability, rate limits, or configured routing
budgets.

Metrics are calculated from each executed run, not preset: precision/recall,
Hit@K, MRR, and nDCG use dataset relevance labels; unlabelled cases are
excluded rather than scored as zero. Answer keyword coverage, normalized
exact match, token Jaccard, and source-token coverage are explicitly
**heuristics** and are not proof of answer relevance, factuality, faithfulness,
or groundedness. Citation precision measures whether generated citation IDs
are present in retrieved IDs; it does not validate citation semantics.
Latency is measured wall-clock stage timing; an absent stage is marked
unavailable/not used, not reported as zero. Actual provider usage is included
only when returned by the provider, cost remains unknown when usage or pricing
is missing, and actual billing is always reported as unknown because provider
invoices are not available. Cache savings are estimated only from recorded
generation-cost metadata and are not actual measured savings.

API operations:

- `POST /api/v1/evaluation/run` JSON body:
  `{"dataset_id":"synthetic-rag-v1","k_values":[1,3,5],"compare_cache":true,"compare_retrieval":true}`.
- `GET /api/v1/evaluation/results?limit=50` lists the authenticated tenant's
  recent runs; `GET /api/v1/evaluation/results/{run_id}` returns one owned run.
- `GET /api/v1/evaluation/compare?left_run_id=…&right_run_id=…` compares two
  tenant-owned runs and flags differing datasets, versions, or configurations.
- `GET /api/v1/evaluation/health`, `/datasets`, and `/metrics` provide
  readiness, available datasets, and aggregate run counts.

Results retain metric values and case IDs/citation identifiers, not raw query
or document content. Compare-cache runs execute an initial query, a cache
replay, and a cache-bypass request; provider calls therefore can cost up to
three generations per case and are subject to the run-level estimated-cost
cap. CLI-generated reports should be treated as reproducible experiment
artifacts for that exact dataset/configuration, not as general model-quality
claims.

#### Verified starter benchmark result

The included synthetic dataset was executed in this checkout with the offline
CLI (run `5581ea4e-a25b-4870-88db-e87e7659fef1`): 20/20 cases completed. This
is a reproducibility check against a four-document synthetic corpus, using
the deterministic demo hash embedder and local extractive answerer; provider
calls were disabled. It is not a representative production/model-quality
benchmark.

| Metric | Measured result |
|---|---:|
| Precision@1 / Recall@1 / Hit@1 / MRR@1 | 1.000 / 1.000 / 1.000 / 1.000 |
| Precision@3 / Recall@3 / Hit@3 / MRR@3 | 0.333 / 1.000 / 1.000 / 1.000 |
| Precision@5 / Recall@5 / Hit@5 / MRR@5 | 0.200 / 1.000 / 1.000 / 1.000 |
| Citation precision | 1.000 (20 labeled cases) |
| Heuristic keyword coverage | 1.000 (20 labeled cases) |
| Exact answer match | 0.150 (20 labeled cases) |
| Heuristic token Jaccard similarity | 0.495 (20 labeled cases) |
| Heuristic source-token coverage | 1.000 (20 labeled cases) |
| Mean total request latency / P95 | 10.745 ms / 12.248 ms |
| Exact cache replays / answer generations avoided | 20 / 20 |
| Estimated cost / actual cost / estimated cache savings | Unknown / Unknown / Unknown |

Costs and savings are unknown because this offline run had no provider-reported
token usage or configured price; no money-saving claim is made. The JSON and
Markdown outputs are the executed report:
[JSON](evaluation/reports/5581ea4e-a25b-4870-88db-e87e7659fef1.json) ·
[Markdown](evaluation/reports/5581ea4e-a25b-4870-88db-e87e7659fef1.md).

#### Verified baseline-vs-intelligence retrieval comparison

Run `fa6783c4-dcab-4355-aaa9-daaedb8a978e` measured the `--compare-retrieval`
path against the same 20-case, four-document synthetic dataset. It used the
deterministic demo hash embedder, local extractive answerer, and no reranker or
external provider. The comparison explicitly runs the intelligence pipeline
even when the application master flag is off; its individual stage toggles
remain in effect. This small corpus has no follow-up cases and does not
establish general relevance improvements.

| Metric | Baseline | Intelligence |
|---|---:|---:|
| Precision@1 / Recall@1 | 1.000 / 1.000 | 1.000 / 1.000 |
| Precision@3 / Recall@3 | 0.333 / 1.000 | 0.333 / 1.000 |
| Precision@5 / Recall@5 | 0.200 / 1.000 | 0.200 / 1.000 |
| MRR@5 / nDCG@5 | 1.000 / 1.000 | 1.000 / 1.000 |
| Mean retrieval latency / P95 | 1.672 / 2.042 ms | 4.137 / 5.210 ms |
| Embedding input tokens | 123 | 320 |

On this synthetic dataset, retrieval metrics were unchanged while the
intelligence path was slower and used 197 more embedding input tokens. The
embedding price was not configured, so cost is unpriced; provider billing and
answer-generation costs are excluded. This is a useful neutral benchmark
result, not evidence that the features improve production retrieval.
The [JSON report](evaluation/reports/fa6783c4-dcab-4355-aaa9-daaedb8a978e.json)
and [Markdown report](evaluation/reports/fa6783c4-dcab-4355-aaa9-daaedb8a978e.md)
contain per-case measurements and full configuration.

## Roles & permissions

| Capability | ADMIN | EDITOR | VIEWER |
|---|:---:|:---:|:---:|
| Manage users and roles | ✓ | — | — |
| Manage document grants | ✓ | — | — |
| Read all tenant documents | ✓ | — | — |
| Read owned/granted documents | ✓ | ✓ | ✓ |
| Upload documents | ✓ | ✓ | — |
| Edit/delete owned or edit-granted docs | ✓ | ✓ | — |
| Query permitted documents | ✓ | ✓ | ✓ |
| Run/view evaluations and evaluation history | ✓ | — | — |
| View tenant settings | ✓ | — | — |

Document permissions are tenant-scoped. Retrieval and semantic-cache access are constrained by the user's allowed document scope.

## Configuration

Use `.env.example` as the reference. Common settings:

| Variable | Purpose |
|---|---|
| `APP_ENV` | development / testing / production |
| `CORPUS_DIR` | Document storage directory |
| `CHUNK_SIZE`, `CHUNK_OVERLAP` | Chunking configuration |
| `RETRIEVAL_CANDIDATE_MULTIPLIER`, `RRF_RANK_CONSTANT` | Candidate pool size and reciprocal-rank fusion configuration |
| `RETRIEVAL_INTELLIGENCE_ENABLED` | Opt-in master flag for query rewriting, multi-query, adaptive depth, and compression |
| `QUERY_REWRITING_ENABLED`, `MULTI_QUERY_RETRIEVAL_ENABLED`, `ADAPTIVE_TOP_K_ENABLED`, `CONTEXTUAL_COMPRESSION_ENABLED` | Individual intelligence-stage toggles |
| `RETRIEVAL_MULTI_QUERY_MAX_QUERIES` | Maximum generated search queries (1–5) |
| `EMBEDDING_PRICE_PER_1M_TOKENS_USD` | Optional price used only for estimated retrieval-comparison embedding cost |
| `RERANKER_ENABLED`, `RERANKER_MODEL_NAME` | Optional local Sentence Transformers cross-encoder |
| `EMBEDDING_MODEL_NAME`, `EMBEDDING_DEVICE` | Embedding model and device |
| `QDRANT_USE_LOCAL_STORAGE`, `QDRANT_LOCAL_PATH` | Embedded/local Qdrant settings |
| `QDRANT_URL`, `QDRANT_API_KEY` | Remote Qdrant configuration |
| `SEMANTIC_CACHE_ENABLED` | Enable/disable semantic caching |
| `SEMANTIC_CACHE_THRESHOLD`, `SEMANTIC_CACHE_TTL_SECONDS` | Semantic similarity threshold and expiry for exact and semantic entries |
| `LLM_PROVIDER` | Provider selection (mock/local or configured external adapter) |
| `OPENAI_API_KEY`, `GROQ_API_KEY`, `GEMINI_API_KEY` | Optional provider credentials |
| `OLLAMA_BASE_URL` | Ollama endpoint |
| `ROUTING_ENABLED`, `ROUTING_ECONOMY_ENABLED`, `ROUTING_STANDARD_ENABLED`, `ROUTING_PREMIUM_ENABLED` | Routing policy/tier toggles |
| `ECONOMY_PROVIDER`, `STANDARD_PROVIDER`, `PREMIUM_PROVIDER` and model-name variants | Tier-specific provider/model overrides |
| `MAX_MODEL_TIER`, `PREFER_LOW_COST_ROUTING`, `PREFER_LOW_LATENCY_ROUTING` | Tier cap and routing preferences |
| `ROUTING_LOW_RETRIEVAL_CONFIDENCE`, `ROUTING_MIN_CONTEXT_QUALITY`, query word thresholds | Deterministic routing thresholds |
| `FALLBACK_PROVIDER`, `FALLBACK_MODEL_NAME`, `ROUTING_FALLBACK_ENABLED`, `ROUTING_MAX_FALLBACK_ATTEMPTS` | Bounded provider fallback |
| `PROVIDER_TIMEOUT_SECONDS`, `PROVIDER_RETRY_COUNT` | Shared provider timeout/retry behavior |
| `MODEL_PRICING_USD_PER_1M` | Per-provider/model input/output price JSON; omitted pricing means unknown cost |
| `PER_REQUEST_BUDGET_USD`, `DAILY_BUDGET_USD` | Optional estimated-cost limits; daily tracking requires SQLite |
| `AUTHENTICATION_REQUIRED`, `AUTH_SECRET_KEY` | Built-in authentication and signing secret |
| `AUTH_ACCESS_TOKEN_TTL_MINUTES`, `AUTH_REFRESH_TOKEN_TTL_DAYS` | Session token lifetimes |
| `CORS_ALLOWED_ORIGINS` | Explicit allowed browser origins |
| `MAX_DOCUMENT_BYTES` | Upload size limit |
| `RATE_LIMIT_REQUESTS_PER_MINUTE` | Per-process rate limit |
| `DATABASE_URL`, `MAX_METRIC_RECORDS` | SQLite metrics/auth database and record cap |
| `EVALUATION_DATABASE_URL` | Separate persistent SQLite evaluation history |
| `EVALUATION_DATASET_DIR`, `EVALUATION_MAX_DATASET_BYTES`, `EVALUATION_MAX_CASES` | Local benchmark registry and input limits |
| `EVALUATION_RETENTION_RUNS` | Per-tenant cap on retained evaluation runs |
| `EVALUATION_ALLOW_PROVIDER_CALLS`, `EVALUATION_MAX_ESTIMATED_COST_USD` | Explicit opt-in and hard estimated spend cap for evaluation provider calls |

See comments in `.env.example` for the full set of options and constraints.

## Security notes

- Keep secrets in environment variables or a secret manager; do not commit `.env`.
- For production, use HTTPS, secure origins, remote HTTPS Qdrant with API-key protection, and managed secrets.
- Local embedded Qdrant is intended for single-process development and must not be shared between server processes.
- Uploaded files are limited to TXT, PDF, and DOCX and have validation/size limits; the project does not include antivirus scanning or OCR for scanned PDFs.
- External answer providers receive the question and retrieved excerpts. Review their data policies before enabling them.
- Authentication, tenant isolation, and caching reduce risk but are not a replacement for a deployment threat model or security audit.

## Testing & checks

Backend (from root):

```powershell
python -m pytest
ruff check backend tests
python -m compileall -q backend tests
python -m backend.app.services.evaluation_cli --dataset synthetic-rag-v1 --k 1 3 5
```

Frontend (from `frontend`):

```powershell
npm ci
npm test
npm run lint
npm run build
```

Automated provider tests mock provider responses. They do not validate live credentials, provider availability, billing, or model quality.

## Known limitations

- Prototype status: no independent security audit, penetration test, or deployment load/resilience validation.
- No SSO/OIDC, MFA, email verification, password reset, signing-key rotation, or enterprise identity lifecycle.
- Public registration creates a new tenant; it does not join an existing tenant.
- Existing corpus/vector data may require deliberate migration or re-indexing when tenant-scoped auth is enabled.
- Audit events are not exported to a centralized SIEM.
- Rate limiting is process-local and not shared across instances.
- SQLite only; no PostgreSQL support or distributed analytics.
- Local embedded Qdrant is single-process; production setup requires remote Qdrant.
- No Docker/Compose deployment files, centralized monitoring, automated backups, or disaster-recovery configuration.
- Retrieval, extractive answers, provider confidence, and cache similarity are not guarantees of factual correctness.
- Model routing is deterministic but uses simple task/query cues and retrieval scores, not a learned complexity classifier. Budget preflight token counts are approximate and must not be interpreted as reported usage or billing.
- BM25 currently scores the tenant- and permission-filtered Qdrant corpus by scrolling its stored chunk payloads; very large corpora should use a persistent lexical index. Cross-encoder reranking is disabled by default and requires the configured model to be available locally or downloadable in the runtime.
- Legacy vector data may need re-indexing; there is no automatic migration for it.

## Roadmap

- Offline RAG evaluation suite (retrieval quality, citation quality, answer relevance)
- Hybrid retrieval and reranking experiments
- Cost, latency, and cache-hit comparison analytics
- Better feedback and source-preview UX

## License

No license file is currently specified in this repository. Add a LICENSE file before presenting the project as open source for reuse.
