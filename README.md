# Semantic Cache & Cost-Aware RAG Engine

A local-first Retrieval-Augmented Generation (RAG) application that lets users upload documents, ask questions grounded in their content, and reuse semantically similar answers through a tenant-aware cache. Built with **FastAPI**, **React + TypeScript**, **Qdrant**, and **Sentence Transformers**.

> **Status:** Learning and portfolio prototype for local development. It is not production-ready or security-certified.

## Highlights

- **Document-based Q&A:** Upload TXT and parseable PDF documents, chunk them, embed them, and retrieve relevant passages.
- **Semantic answer cache:** Reuses eligible previous answers based on similarity, expiry, tenant/corpus context, and permission scope.
- **Cost-aware provider routing:** Local extractive answering by default, with optional provider adapters and confidence-based escalation.
- **Citations & retrieval signals:** Responses include status, citations, retrieval scores, and cache information.
- **Tenant-aware access control:** Built-in authentication, tenant roles, document grants, and scoped retrieval/cache operations.
- **Workspace dashboard:** React UI for chat, document management, settings, readiness, cache and metrics.
- **Local-first setup:** Embedded Qdrant is used by default; no separate Qdrant server is needed for local development.

## How it works

1. Upload a document.
2. The app parses the file and splits it into overlapping chunks.
3. Sentence Transformers generate embeddings; chunks are indexed in Qdrant.
4. When a question arrives, the app checks the semantic cache within the current tenant/corpus/permission scope.
5. If no suitable cache entry is found, dense vector and BM25 keyword retrieval run with tenant, corpus-version, and allowed-document filters. Reciprocal Rank Fusion combines the ranked lists; an optional local cross-encoder can rerank the candidates.
6. A deterministic router chooses the economy, standard, or premium model from
   task/query intent and retrieval confidence; it falls back within the
   configured maximum tier if a provider is unavailable or fails.
7. The answer provider generates an answer from eligible passages and returns citations.
8. The answer, citations, routing metadata, and known usage metrics are
   returned; eligible answers can be cached.

## Architecture

```text
React + TypeScript (Vite)
        |
        | /api, /auth, /health, /ready
        v
FastAPI backend
  ├── Authentication, sessions, tenant roles & document permissions
  ├── Document validation, parsing & chunking
  ├── Sentence Transformers embeddings
  ├── Qdrant dense retrieval + BM25 / reciprocal-rank fusion
  ├── Optional local cross-encoder reranker
  ├── Qdrant semantic cache
  ├── Deterministic economy/standard/premium model router and bounded fallback
  ├── Local extractive answerer / optional OpenAI, Groq, Gemini, Ollama adapters
  └── SQLite bounded request metrics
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
| Database | SQLite for auth persistence and bounded metrics |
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
| POST | `/api/v1/ingest` | Index tenant documents |
| POST | `/api/v1/ask` | Ask a question against permitted documents |
| GET | `/api/v1/metrics` | Tenant-scoped usage metrics |
| GET | `/api/v1/settings` | ADMIN: application settings |
| GET | `/api/v1/cache/stats` | Cache statistics |
| POST | `/api/v1/cache/invalidate` | Clear tenant cache |
| GET | `/api/v1/routing/status` | ADMIN: configured tier/provider readiness, no credentials |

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

See comments in `.env.example` for the full set of options and constraints.

## Security notes

- Keep secrets in environment variables or a secret manager; do not commit `.env`.
- For production, use HTTPS, secure origins, remote HTTPS Qdrant with API-key protection, and managed secrets.
- Local embedded Qdrant is intended for single-process development and must not be shared between server processes.
- Uploaded files are limited to TXT and PDF and have validation/size limits; the project does not include antivirus scanning or OCR for scanned PDFs.
- External answer providers receive the question and retrieved excerpts. Review their data policies before enabling them.
- Authentication, tenant isolation, and caching reduce risk but are not a replacement for a deployment threat model or security audit.

## Testing & checks

Backend (from root):

```powershell
python -m pytest
ruff check backend tests
python -m compileall -q backend tests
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
