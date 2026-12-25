# Ablation report: realistic-rag-v1 (ollama)

- Date: 2026-12-25
- Provider: `ollama`
- Models per tier: economy `llama3.2:latest`, standard `llama3.2:latest`, premium `gemma4:e4b`
- Prices: OpenAI standard-tier list prices, USD per 1M tokens (gpt-5.4-nano / gpt-5.4-mini / gpt-6.3-astra) (source: https://developers.openai.com/api/docs/pricing, read 2026-12-25)
- Workload: 182 requests = 135 cases + 47 repeats (seed 7)
- Semantic cache threshold: 0.9, top_k: 5

## Modes

> Quality columns come from local models through Ollama (llama3.2:latest / gemma4:e4b). Cost columns are shadow costs: those models' token counts priced at OpenAI standard-tier list prices, USD per 1M tokens (gpt-5.4-nano / gpt-5.4-mini / gpt-6.3-astra). The prices belong to different, hosted models, so cost and quality in one row do not come from the same models.

| Mode | Model calls | Shadow cost | Cost / 1k req | p50 | p95 | Cache hit rate | False hits (of hits) | Correct (answerable) | Refusal accuracy | False refusals |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A_premium_only | 164 | $5.2068 | $28.6086 | 7605 ms | 12550 ms | 0.0% | 0 (not measured) | 98.2% | 94.7% | 0.0% |
| B_cache_only | 114 | $3.6119 | $19.8457 | 6796 ms | 22934 ms | 27.5% | 0 (0.0%) | 97.5% | 94.7% | 0.0% |
| C_routing_only | 165 | $0.5813 | $3.1938 | 1013 ms | 15256 ms | 0.0% | 0 (not measured) | 81.6% | 52.6% | 4.3% |
| D_cache_routing | 116 | $0.4223 | $2.3203 | 945 ms | 9082 ms | 26.9% | 0 (0.0%) | 81.6% | 52.6% | 4.3% |

Quality by split (tuning used the dev split only; see `evaluation/corpus/realistic-v1-splits.json`):

| Mode | Split | Requests | Correct (answerable) | Refusal accuracy | False refusals |
| --- | --- | ---: | ---: | ---: | ---: |
| A_premium_only | dev | 138 | 98.4% | 88.9% | 0.0% |
| A_premium_only | holdout | 44 | 97.1% | 100.0% | 0.0% |
| B_cache_only | dev | 138 | 98.4% | 88.9% | 0.0% |
| B_cache_only | holdout | 44 | 94.1% | 100.0% | 0.0% |
| C_routing_only | dev | 138 | 82.2% | 66.7% | 5.4% |
| C_routing_only | holdout | 44 | 79.4% | 40.0% | 0.0% |
| D_cache_routing | dev | 138 | 82.2% | 66.7% | 5.4% |
| D_cache_routing | holdout | 44 | 79.4% | 40.0% | 0.0% |

Tier counts per mode:

- A_premium_only: {'premium': 164} (errors: 0)
- B_cache_only: {'premium': 114} (errors: 0)
- C_routing_only: {'standard': 154, 'premium': 11} (errors: 0)
- D_cache_routing: {'standard': 108, 'premium': 8} (errors: 0)

## Retrieval strategies (120 labelled cases, document-level labels, depth 15)

| Strategy | Recall@1 | Recall@3 | Recall@5 | Hit@5 | MRR | p50 latency |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| dense | 75.8% | 97.1% | 98.8% | 99.2% | 0.884 | 13 ms |
| bm25 | 86.7% | 100.0% | 100.0% | 100.0% | 0.954 | 3 ms |
| hybrid | 82.1% | 100.0% | 100.0% | 100.0% | 0.932 | 16 ms |
| hybrid_reranker | 94.2% | 99.6% | 100.0% | 100.0% | 0.996 | 810 ms |

## How to read this

- Questions and keyword labels were written by an AI assistant and are not yet human-reviewed; documents describe a fictional company.
- Correctness is a lexical check (all expected keywords present), not a factual judgement.
- Shadow cost = token counts x the price table above. No money was spent in mock, Ollama or dry runs.
- A false hit is a cache hit whose answer was never produced for that question's own group (original + paraphrases).
- Local models cost nothing to run; the shadow cost prices their token counts at hosted list prices, and hosted models would produce different token counts and answers.
- Economy and standard use the same local model in this run.
- Notes regenerated on 2026-12-25 after a report-text fix; measurements unchanged.
- Known undercount (found after this run): model calls whose answer ended as 'insufficient evidence' were neither priced nor counted as model calls, so 'Model calls' and the costs here are too low. Fixed in the runner; see the -ollama-refusal-fix report for a corrected run.
