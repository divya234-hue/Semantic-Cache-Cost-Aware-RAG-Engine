# Configuration

`.env.example` is the authoritative list, with defaults and constraints. This table is a quick index.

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
| `ROUTING_SIMPLE_QUERY_MAX_WORDS` | Longest query that can still route to economy |
| `ROUTING_COMPLEX_QUERY_MIN_WORDS` | Query length that adds a complexity point |
| `ROUTING_PREMIUM_SCORE` | Complexity score that selects premium |
| `ROUTING_INSUFFICIENT_EVIDENCE_CONFIDENCE` | Below this, answer "insufficient evidence" without a model call |
| `ROUTING_WEAK_EVIDENCE_ACTION` | Tier (or `insufficient_evidence`) for weak evidence |
| `ROUTING_ESTIMATED_OUTPUT_TOKENS` | Output tokens assumed for budget preflight |
| `ANSWERABILITY_CHECK_ENABLED` | Refuse without a model call when a named year or identifier is missing from the evidence |
| `FALLBACK_PROVIDER` | Fallback provider |
| `FALLBACK_MODEL_NAME` | Fallback model |
| `ROUTING_FALLBACK_ENABLED` | Enable bounded fallback |
| `ROUTING_MAX_FALLBACK_ATTEMPTS` | Maximum fallback attempts |
| `PROVIDER_TIMEOUT_SECONDS` | Provider timeout |
| `PROVIDER_RETRY_COUNT` | Provider retry count |
| `PROVIDER_MAX_OUTPUT_TOKENS` | Output-token cap sent to OpenAI, Groq (`max_completion_tokens`) and Gemini (`maxOutputTokens`); default 2048. A cut-off answer fails as `output_truncated` (HTTP 502) and is not retried |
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
| `EVALUATION_MAX_CASES` | Maximum evaluation cases (default 150, at most 500) |
| `EVALUATION_RETENTION_RUNS` | Evaluation history retention |
| `EVALUATION_ALLOW_PROVIDER_CALLS` | Enable external evaluation provider calls |
| `EVALUATION_MAX_ESTIMATED_COST_USD` | Evaluation estimated-cost limit |

See `.env.example` for all available options and configuration constraints.

## Retrieval stages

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

### Retrieval comparison CLI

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
