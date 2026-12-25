# Semantic Cache & Cost-Aware RAG Engine

[![CI](https://github.com/divya234-hue/Semantic-Cache-Cost-Aware-RAG-Engine/actions/workflows/ci.yml/badge.svg)](https://github.com/divya234-hue/Semantic-Cache-Cost-Aware-RAG-Engine/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

A multi-tenant RAG service that answers questions from your own documents, with citations. It cuts language-model spend by answering repeated and paraphrased questions from a guarded semantic cache, and by routing the remaining questions between model tiers with an explainable score.

**Stack:** FastAPI, Qdrant, SQLite, Sentence Transformers, React + TypeScript, Docker.

> **Status:** portfolio prototype, not production-ready or security-audited. See [Limitations](#limitations).

## Highlights

- **27% lower estimated model cost from caching**, with no wrong cache hits and no change in measured correctness, on a 182-request benchmark where 26% of requests are repeats or paraphrases.
- **No wrong cached answers on 82 near-miss pairs** (such as "revenue in 2023" vs "revenue in 2024") at the 0.90 similarity threshold. Similarity alone would have served 19 of them. 24 of the pairs were held out from tuning.
- **Five concurrent questions from one tenant finish in about 1 s instead of 5 s** with a simulated 1 s model ([test](tests/unit/test_concurrent_ask.py)), because the model call runs outside the tenant lock.
- **Tenant isolation and document permissions are enforced on every cache hit** and re-checked after generation, so an answer is never returned from documents the user can no longer read.

![Chat page: "What is the nightly hotel cap in standard cities?" answered "180" with travel-expense-policy.txt as the source, followed by the paraphrase "What is the hotel cap per night in standard cities?" answered from the semantic cache in 22 ms with 0 tokens](docs/images/chat.png)

*A paraphrased question served from the semantic cache. Answers from `llama3.2` (standard tier) through Ollama, embeddings from `all-MiniLM-L6-v2`; real local models, not a mock.*

![Overview dashboard for a demo workspace: 4 documents indexed, 2 questions asked, 50% cache hit rate (1 hit, 1 miss), with recent activity and system status](docs/images/dashboard.png)

*The overview after those two questions: 1 cache hit and 1 miss. Same setup: Ollama with `llama3.2` and `all-MiniLM-L6-v2` embeddings.*

<details>
<summary>Documents page</summary>

![Documents page listing four uploaded policy files, each indexed as one chunk, with the ingestion status](docs/images/documents.png)

*The four policy files from the evaluation corpus, uploaded and indexed with `all-MiniLM-L6-v2` embeddings.*

</details>

<!-- DEMO VIDEO: link a 1–2 minute walkthrough (upload → ask → paraphrase → cache hit) here -->

## Features

- **Answers with citations** from uploaded TXT, PDF or DOCX files.
- **Hybrid retrieval:** dense vectors and BM25 combined with Reciprocal Rank Fusion, plus an optional cross-encoder reranker.
- **Guarded semantic cache:** paraphrases reuse a cached answer; a rule-based guard rejects near misses that differ in a number, year, version, name, place, product or department.
- **Cost-aware routing:** an explainable complexity score picks the economy, standard or premium tier, with a maximum tier and per-request and daily budgets. Questions without supporting evidence get "insufficient evidence" without a model call.
- **Multi-tenant access control:** tenants, ADMIN/EDITOR/VIEWER roles, per-document permissions, and cookie sessions protected by CSRF tokens.
- **Background ingestion** with persistent jobs, progress, retries and recovery of stale jobs.
- **Reproducible evaluation:** retrieval metrics, a cache-threshold study, a routing study and a four-mode cost ablation on labelled datasets in [`evaluation/`](evaluation/).

## Architecture

```mermaid
flowchart LR
    UI[React SPA] -->|/auth /api, cookies + X-CSRF-Token| API[FastAPI]
    API --> AUTH[Auth, roles,<br/>document permissions]
    API --> ING[Ingestion jobs] --> EMB[Sentence Transformers] --> Q[(Qdrant<br/>chunks + cache)]
    API --> ASK[RagService.ask]
    ASK -->|1. exact / semantic lookup<br/>+ semantic guard| CACHE[Answer cache]
    CACHE --- Q
    ASK -->|2. retrieval pipeline| RET[Dense + BM25 → RRF<br/>→ optional reranker]
    RET --- Q
    ASK -->|3. route| ROUTER[Complexity score<br/>+ evidence check<br/>+ budgets]
    ROUTER --> ECO[Economy] & STD[Standard] & PRE[Premium]
    API --> DB[(SQLite: users, jobs,<br/>metrics, budgets)]
```

An `ask` request runs in three steps, so one tenant's slow model call does not block that tenant's other requests:

1. **Under the tenant lock:** cache lookup and retrieval. A snapshot is taken of the cache generation, corpus version and permission scope.
2. **Without the lock:** routing and answer generation.
3. **Under the lock again:** re-validation. If permissions changed, the answer is not returned (one retry, then HTTP 503 with `Retry-After`). If the generation or corpus changed, the answer is not cached.

More detail is in [docs/internals.md](docs/internals.md).

## Results

The cost ablation runs the same 182-request workload in four modes. Full tables, caveats, retrieval and routing results are in [docs/results.md](docs/results.md).

> **Quality comes from local models** through Ollama (`llama3.2` 3.2B for the cheaper tiers, `gemma4:e4b` as premium). **Prices are OpenAI list prices** applied to those models' token counts, so cost and quality in one row do not come from the same models. No paid API was called.

| Mode | Estimated cost / 1k requests | Correct (answerable) | Refusal accuracy (unanswerable) |
| --- | ---: | ---: | ---: |
| A: premium only, no cache | $30.95 | 95.1% | 100% |
| B: cache only | $22.64 | 95.1% | 100% |
| C: routing only | $4.90 | 86.5% | 73.7% |
| D: cache + routing | $3.43 | 86.5% | 73.7% |

- **Caching** cut the estimated cost by 27% with no loss in quality. Most of that saving comes from the 26% of requests that repeat earlier questions.
- **Caching plus routing** cut it by 89%, **but** correctness fell from 95.1% to 86.5% and refusal accuracy from 100% to 73.7%. Mode C shows the same quality as D, so that loss comes from routing to the smaller model, not from caching.
- **Caveats:** the 135 questions were written by an AI assistant and have not yet been reviewed by a human. Correctness is a keyword check, not a factual judgement. Some fixes were tuned on benchmark questions, so these numbers are optimistic.

## Quick start

### Docker (recommended)

Requires Docker with Compose v2. This starts Qdrant, the backend and the frontend behind nginx.

```powershell
git clone https://github.com/divya234-hue/Semantic-Cache-Cost-Aware-RAG-Engine.git
cd Semantic-Cache-Cost-Aware-RAG-Engine

$env:AUTH_SECRET_KEY = python -c "import secrets; print(secrets.token_urlsafe(48))"
docker compose up --build
```

Open http://127.0.0.1:8080, register (this creates a tenant and its ADMIN account), upload a document and ask a question. Ask a paraphrase to see a cache hit.

If port 8080 is taken, set `$env:FRONTEND_PORT = "8090"` first.

The default answer provider is the free local extractive `mock`. To use a real model, set `LLM_PROVIDER`, the model names and the provider's API key before running `docker compose up`. For Ollama on the host, set `LLM_PROVIDER=ollama`; it is reached at `host.docker.internal:11434`, or set `DOCKER_OLLAMA_BASE_URL`. Compose also reads these values from a local `.env`. Secrets are read from the environment at runtime and are never built into the images.

### Local development

Requires Python 3.12+ and Node.js 22.

```powershell
Copy-Item .env.example .env          # then set AUTH_SECRET_KEY in .env
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
alembic upgrade head
uvicorn backend.app.main:app --host 127.0.0.1 --port 8000

# second terminal
cd frontend
npm ci
npm run dev                           # http://localhost:5173
```

### Tests

```powershell
python -m pytest
ruff check backend tests
cd frontend; npm test; npm run lint; npm run build; cd ..
```

The evaluation commands are in [docs/results.md](docs/results.md#reproduce-the-results).

## Design decisions

- **Only the model call runs outside the tenant lock;** a per-tenant cache generation counter catches permission edits and invalidations that a corpus version would miss.
- **The cache is guarded by rules, not a higher threshold:** raising the threshold lost paraphrases about as fast as it removed near misses.
- **Routing is a deterministic score,** so every decision names its signals and can be tested.
- **Weak evidence does not buy a stronger model:** with nothing relevant retrieved, the answer is "insufficient evidence" instead of a premium call.
- **Follow-up questions get the recent conversation as context, never as evidence,** and their answers stay out of the shared cache.
- **Costs are never invented:** missing usage or pricing is reported as unknown, and benchmark costs are labelled as estimates.

## Limitations

- **Unreviewed benchmark:** the questions were written by an AI assistant, and correctness is a keyword check.
- **Tuned on benchmark questions:** some fixes were designed after looking at benchmark failures, so the full-benchmark numbers are optimistic.
- **Routing costs quality with a small model:** with `llama3.2` as the cheaper tier, refusal accuracy is 73.7%.
- **Economy tier never chosen:** with the default settings the router never picked it on this corpus ([why](docs/results.md#why-the-economy-tier-is-never-chosen)).
- **No paid provider run yet:** answer quality with hosted models was not measured.
- **Single-instance design:** SQLite, process-local rate limiting, no backups or load testing.
- **Basic authentication only and no security audit:** no SSO, MFA or password reset.

See the [full list of limitations](docs/results.md#full-list-of-limitations).

## Documentation

- [docs/results.md](docs/results.md): all measured results, how to reproduce them, full limitations
- [docs/internals.md](docs/internals.md): request flow, retrieval, ingestion, cache, routing, security notes
- [docs/api.md](docs/api.md): API endpoints, roles and permissions
- [docs/configuration.md](docs/configuration.md): environment variables (`.env.example` is the full list)
- [docs/starter-benchmark.md](docs/starter-benchmark.md): the original 20-question synthetic benchmark
- [evaluation/corpus/](evaluation/corpus/): ablation documents and questions

## License

Released under the [MIT License](LICENSE).
