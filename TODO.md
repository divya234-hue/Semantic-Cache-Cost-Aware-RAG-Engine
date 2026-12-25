# Upgrade roadmap

The requested production upgrade spans multiple independent subsystems. This
file tracks implementation honestly; a phase is complete only after its
focused tests pass.

## Status

- [x] Phase 1 — Inspect architecture and record the baseline.
- [x] Phase 2 — Dense + BM25 retrieval, reciprocal-rank fusion, and optional
  local cross-encoder reranking.
- [x] Phase 3 — Exact-match cache, bypass, and freshness/permission validation.
- [x] Phase 4 — Deterministic cost-aware routing, provider fallback, and explicitly estimated-vs-actual cost reporting.
- [x] Phase 5 — Persistent observability and reproducible evaluation with a
  20-case starter dataset and JSON/Markdown reports.
- [x] Phase 6 — Asynchronous ingestion, progress, retry, duplicate detection,
  versioning, and vector cleanup.
- [ ] Phase 7 — Frontend retrieval controls, ingestion status, source previews,
  and analytics visualizations backed by real events.
- [ ] Phase 8 — Security review and automated tenant/cache permission-boundary
  tests.
- [ ] Phase 9 — Docker/Compose, health checks, and CI for backend and frontend.
- [ ] Phase 10 — Document verified behavior, setup, measured evaluation results,
  and deployment limitations.

## Advanced retrieval intelligence

- [x] Add opt-in deterministic follow-up rewriting, bounded multi-query
  retrieval with RRF, adaptive initial depth and weak-evidence widening, and
  lexical contextual compression.
- [x] Preserve tenant/document filters on every retrieval query and enforce a
  post-fusion permission boundary before reranking/compression.
- [x] Add retrieval-only baseline comparison reporting Precision@K, Recall@K,
  MRR, nDCG, measured per-case latency, embedding token counts, and optional
  explicitly estimated embedding cost.
- [x] Expose comparison in the evaluation UI and offline CLI; document
  configuration, methodology, and known lexical-rewrite/compression limits.
- [x] Run and record a reproducible baseline-vs-intelligence benchmark after
  integration tests. On the included 20-case synthetic dataset, relevance
  metrics were unchanged, while mean/P95 retrieval latency increased from
  1.672/2.042 ms to 4.137/5.210 ms and embedding input tokens increased from
  123 to 320. Embedding price was unconfigured; results do not establish
  production relevance.

## Remaining work by capability

- Retrieval: add metadata filters once document metadata has a validated,
  tenant-scoped schema; BM25 currently scans the allowed Qdrant payloads.
- Documents: upload-time byte-identical duplicate detection and per-document
  versions are implemented. External filesystem edits are not represented in
  the document-generation snapshot and require an explicit reindex.
- Cache: add cache-entry eviction/compaction for expired exact-match records;
  document freshness is currently validated through application-triggered
  corpus invalidation/reindexing. External filesystem edits are not detected
  until the corpus is reindexed.
- Routing: the deterministic economy/standard/premium policy, availability
  checks, maximum-tier behavior, and bounded timeout/rate-limit fallback are
  implemented and tested. The policy uses explicit simple-query intent and
  retrieval quality; it is not a learned classifier.
- Cost: token usage is nullable when the provider omits it; configured
  provider/model prices produce estimates, not actual billing. Per-request and
  daily budgets use approximate preflight token estimates. Configure reliable
  current model prices before enabling budget limits.
- Observability: evaluation stage timings and optional routing events are
  persisted separately. Add date-filtered time-series charts for interactive
  request metrics; the existing dashboard still shows summary metrics.
- Evaluation: the starter benchmark is synthetic and uses lexical heuristics.
  Add independently authored, representative datasets before using results to
  compare production models; these scores do not establish factuality or
  faithfulness.
- Ingestion: tenant-scoped jobs use database compare-and-set claims, per-claim
  leases, heartbeats, bounded retries, stale-job recovery, active-job
  coalescing, and one follow-up pass when a document generation changes during
  processing. Deterministic Qdrant upserts make retries idempotent and older
  points are cleaned after replacement. The API process runs the worker; add an
  external distributed queue and job-retention policy before multi-instance
  production operation. Database job state and vector writes are not
  transactional, and filesystem edits outside the API are not generation
  tracked.
- Frontend: add source previews, feedback, streaming if supported by the API,
  and richer analytics. Existing chats are in-tab and current metrics are
  summaries, not time-series graphs.
- Security/deployment: review prompt-injection handling and default
  authentication policy; add shared rate limits, containerized setup, health
  checks, and CI. The current rate limiter is process-local.
- Documentation: add deployment instructions, measured evaluation results,
  screenshots, and a deployment roadmap after their corresponding features
  exist.

## Phase 6 implementation and validation

- Added persistent tenant-scoped ingestion jobs with status and stage progress.
  Claims, heartbeats, progress, retries, completions, and stale recovery are
  conditional on the current job lease. A partial unique index limits each
  tenant to one active job; duplicate requests coalesce and changed document
  generations request a follow-up pass. Retries use bounded exponential
  backoff, and failed jobs can be retried by ADMIN/EDITOR users.
- Upload and corpus re-index actions in the React client queue jobs and poll
  status. The existing synchronous `/api/v1/ingest` endpoint remains available
  for compatibility.
- Added DOCX upload validation and text extraction alongside TXT/PDF, exact
  uploaded-byte duplicate detection per tenant, and per-document version
  increments when replacing content. Qdrant corpus upserts publish the new
  version before removing points from older versions.
- The durable job metadata is stored in the existing application database.
  The worker shares the API process lifecycle; this is not a distributed task
  service. Embedded local Qdrant remains single-process only. A crash between
  vector upsert and old-version cleanup can leave stale points until recovery
  replays the idempotent upsert. The latest indexed generation is selected
  after restart, so older points are not searched while cleanup is pending. Job
  retention and external filesystem change detection remain unimplemented.
- Validation:
  - Full backend suite — 74 passed; focused ingestion/recovery/tenant/vector
    tests — 20 passed.
  - Ruff lint and changed-file format checks — passed.
  - Frontend tests — 7 passed; TypeScript check and production build — passed.
  - Frontend lint — passed with the existing `react(set-state-in-effect)`
    warning in `frontend/src/App.tsx`.
  - Alembic upgrade to head and cleanup of duplicate active jobs — verified on
    temporary SQLite databases; no persistent local database was changed.

## Completed Phase 2 details

- Dense and BM25 retrieval use the same tenant, corpus-version, and allowed
  document filters.
- Reciprocal Rank Fusion combines the two ranked lists; the candidate pool and
  RRF smoothing constant are configurable.
- A local cross-encoder reranker is opt-in. Its raw score is kept separate from
  dense and BM25 scores.
- Permission-filter incompatibility fails closed rather than searching
  unscoped chunks.
- Focused tests cover BM25 ranking, fusion, reranking, service integration, and
  tenant/document filtering.

## Baseline findings

- The backend has tenant-aware auth, document grants, a semantic Qdrant cache,
  provider adapters, and bounded SQLite request metrics.
- At baseline, retrieval was dense-only. Ingestion and embedding are still
  synchronous.
- The initial `python -m pytest -q` baseline had 27 passing tests and one
  pre-existing failure because `tests/unit/test_environment.py` expects
  `evaluation/datasets/`; placeholder evaluation folders now satisfy that
  structural check without claiming evaluation results.
- Frontend tests/build could not start because frontend dependencies are not
  installed in this checkout.
- No evaluation scores or cost savings were measured at baseline; verified
  synthetic-run results are documented in the Phase 5 section below.

## Phase 2 validation

- `python -m pytest -q` — 34 passed.
- `python -m ruff check backend tests` — passed.
- Changed-file Ruff formatting check — passed.
- `python -m compileall -q backend tests` — passed.
- The frontend was not modified; its baseline test/build commands could not
  start because `node_modules` is absent.

## Phase 3 implementation

- Added separate exact normalized-query and semantic-vector cache paths.
- Cache keys/filters include tenant, permission scope, corpus version, and
  `top_k`; cached citation document IDs are independently validated against
  current permissions before returning an answer.
- Both paths enforce TTL. Cache bypass skips reads and writes. Cache decisions
  are returned as response metadata and logged without query text.
- Document upload/delete, ingestion, explicit invalidation, and permission
  changes purge tenant cache entries; each cache hit also validates cited
  document IDs against the current allowed-document set.
- SQLite request metrics now persist exact/semantic hits, misses, bypasses,
  invalidated decisions, invalidation events, and estimated savings. Savings
  use cached response cost metadata only and are explicitly labeled estimated.
- Validation:
  - `python -m pytest -q` — 37 passed.
  - `python -m ruff check backend tests` — passed.
  - Changed-file `ruff format --check` — passed.
  - `python -m compileall -q backend tests` — passed.
- Repository-wide format check still flags three untouched baseline files:
  `backend/app/__init__.py`, `backend/app/core/__init__.py`, and
  `backend/app/services/document_loader.py`.

## Phase 4 implementation and validation

- Added a deterministic economy/standard/premium model router using task/query
  intent, retrieval confidence and context quality, tier availability, and
  configured request/daily budget limits. The maximum tier is enforced before
  any provider call.
- Added bounded fallback for provider timeouts, rate limits, and other typed
  provider failures, including an optional explicit fallback provider/model.
  Routing and fallback/error/usage/cost events use request IDs and
  non-sensitive reason codes; prompts and query text are not logged.
- Preserved existing provider adapters and response fields. New optional
  metadata includes selected provider/model/tier, reason, fallback state,
  latency, nullable token usage, and estimated/unknown cost. Cache hits bypass
  generation and report routing as not required.
- Usage is only populated from provider-reported token counts. Configured
  model prices produce cost estimates; missing prices or usage produce unknown
  cost rather than zero. Budget preflight token counts are estimates and are
  not exposed as actual usage.
- Persisted routing events and concurrency-safe, tenant/day-scoped SQLite
  budget reservations. Added an admin-only routing status endpoint and
  dashboard display of route, cost status, latency, and model usage.
- Validation:
  - `python -m pytest -q` — 52 passed, 2 upstream deprecation warnings.
  - `python -m ruff check backend tests` — passed.
  - Changed-file `ruff format --check` — passed.
  - `python -m compileall -q backend tests` — passed.
  - `git diff --check` — passed.
  - `.env.example` parsed with a valid test-only auth secret.
  - Frontend `npm test` — 5 passed; `npm run build` — passed.
  - Frontend `npm run lint` — exited successfully with one
    `react(set-state-in-effect)` warning at `frontend/src/App.tsx:180`.

## Phase 5 implementation and validation

- Added validated JSON/JSONL dataset loading with size, case-count,
  identifier, duplicate-ID, and document-reference checks. The starter dataset
  contains 20 synthetic cases and four synthetic documents.
- Evaluation runs build a temporary Qdrant index/cache seeded only from the
  selected dataset. They do not read tenant documents or write to the live
  request-metrics database/cache. Persistent run history and optional routing
  events use a separate tenant-scoped SQLite store with bounded per-tenant
  retention. The API is ADMIN-only and limits concurrency per process.
- Added retrieval precision/recall, Hit@K, MRR, and nDCG using relevance
  labels; answer lexical heuristics and citation-ID precision; measured
  per-stage latency summaries; cache replay/bypass comparisons; routing,
  token/cost summaries; and configuration-aware run comparison.
- Missing labels, provider usage, pricing, actual billing, and unavailable
  stages remain `null`/unknown rather than receiving fabricated values.
  Answer metrics are lexical indicators, not proof of answer relevancy,
  factuality, faithfulness, or groundedness.
- Added an offline CLI using a deterministic hash embedder and local
  extractive answerer for datasets marked synthetic. Provider calls are
  disabled by default; enabling them requires an explicit per-run estimated
  cost cap. JSON and Markdown reports are generated per execution.
- Verified synthetic run `5581ea4e-a25b-4870-88db-e87e7659fef1`: 20/20 cases
  completed. Recall@1/3/5 was 1.0; precision@1/3/5 was 1.0/0.333/0.2; MRR@5
  was 1.0; mean total request latency/P95 was 10.745/12.248 ms. This offline
  run had no provider pricing or token usage, so cost and savings are unknown.
  See the JSON and Markdown report links in README.
  
- Validation:
  - `python -m pytest -q` — 63 passed, 2 upstream deprecation warnings.
  - `python -m ruff check backend tests` — passed.
  - Changed-file Ruff formatting check — passed.
  - Full Ruff format check reports three untouched baseline files:
    `backend/app/__init__.py`, `backend/app/core/__init__.py`, and
    `backend/app/services/document_loader.py`.
  - `python -m compileall -q backend tests` — passed.
  - `git diff --check` — passed.
  - Frontend `npm test` — 6 passed; `npm run build` — passed.
  - Frontend `npm run lint` — exited successfully with the existing
    `react(set-state-in-effect)` warning at `frontend/src/App.tsx:182`.
