# Ablation report: realistic-rag-v1 (mock)

- Date: 2026-12-25
- Provider: `mock`
- Models per tier: economy `mock-economy`, standard `mock-standard`, premium `mock-premium`
- Prices: OpenAI standard-tier list prices, USD per 1M tokens (gpt-5.4-nano / gpt-5.4-mini / gpt-6.3-astra) (source: https://developers.openai.com/api/docs/pricing, read 2026-12-25)
- Workload: 182 requests = 135 cases + 47 repeats (seed 7)
- Semantic cache threshold: 0.9, top_k: 5

## Modes

> Quality columns come from the mock extractive answerer (the same answer on every tier). Cost columns price its estimated token counts at OpenAI standard-tier list prices, USD per 1M tokens (gpt-5.4-nano / gpt-5.4-mini / gpt-6.3-astra). No model was called, so neither column describes a real model.

| Mode | Model calls | Shadow cost | Cost / 1k req | p50 | p95 | Cache hit rate | False hits (of hits) | Correct (answerable) | Refusal accuracy | False refusals |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A_premium_only | 176 | $2.5270 | $13.8847 | 22 ms | 31 ms | 0.0% | 0 (not measured) | 81.6% | 15.8% | 1.8% |
| B_cache_only | 124 | $1.7734 | $9.7438 | 41 ms | 57 ms | 28.6% | 0 (0.0%) | 81.6% | 15.8% | 1.8% |
| C_routing_only | 176 | $0.3880 | $2.1320 | 23 ms | 30 ms | 0.0% | 0 (not measured) | 81.6% | 15.8% | 1.8% |
| D_cache_routing | 124 | $0.2734 | $1.5024 | 43 ms | 59 ms | 28.6% | 0 (0.0%) | 81.6% | 15.8% | 1.8% |

Quality by split (tuning used the dev split only; see `evaluation/corpus/realistic-v1-splits.json`):

| Mode | Split | Requests | Correct (answerable) | Refusal accuracy | False refusals |
| --- | --- | ---: | ---: | ---: | ---: |
| A_premium_only | dev | 138 | 82.2% | 22.2% | 0.8% |
| A_premium_only | holdout | 44 | 79.4% | 10.0% | 5.9% |
| B_cache_only | dev | 138 | 82.2% | 22.2% | 0.8% |
| B_cache_only | holdout | 44 | 79.4% | 10.0% | 5.9% |
| C_routing_only | dev | 138 | 82.2% | 22.2% | 0.8% |
| C_routing_only | holdout | 44 | 79.4% | 10.0% | 5.9% |
| D_cache_routing | dev | 138 | 82.2% | 22.2% | 0.8% |
| D_cache_routing | holdout | 44 | 79.4% | 10.0% | 5.9% |

Tier counts per mode:

- A_premium_only: {'premium': 176} (errors: 0)
- B_cache_only: {'premium': 124} (errors: 0)
- C_routing_only: {'standard': 165, 'premium': 11} (errors: 0)
- D_cache_routing: {'standard': 116, 'premium': 8} (errors: 0)

## Retrieval strategies (120 labelled cases, document-level labels, depth 15)

| Strategy | Recall@1 | Recall@3 | Recall@5 | Hit@5 | MRR | p50 latency |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| dense | 75.8% | 97.1% | 98.8% | 99.2% | 0.884 | 16 ms |
| bm25 | 86.7% | 100.0% | 100.0% | 100.0% | 0.954 | 4 ms |
| hybrid | 82.1% | 100.0% | 100.0% | 100.0% | 0.932 | 21 ms |
| hybrid_reranker | 94.2% | 99.6% | 100.0% | 100.0% | 0.996 | 991 ms |

## How to read this

- Questions and keyword labels were written by an AI assistant and are not yet human-reviewed; documents describe a fictional company.
- Correctness is a lexical check (all expected keywords present), not a factual judgement.
- Shadow cost = token counts x the price table above. No money was spent in mock, Ollama or dry runs. Mock token counts are estimated from characters / 4.
- A false hit is a cache hit whose answer was never produced for that question's own group (original + paraphrases).
- Mock answers are extractive and identical across tiers, so mock correctness does not show a quality difference between models, and the mock never refuses on its own: mock refusal accuracy only reflects retrieval-score refusals.
