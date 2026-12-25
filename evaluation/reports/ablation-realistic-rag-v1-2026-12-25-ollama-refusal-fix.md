# Ablation report: realistic-rag-v1 (ollama-refusal-fix)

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
| A_premium_only | 178 | $5.6328 | $30.9492 | 6811 ms | 19771 ms | 0.0% | 0 (not measured) | 95.1% | 100.0% | 2.5% |
| B_cache_only | 130 | $4.1213 | $22.6443 | 8416 ms | 19029 ms | 26.4% | 0 (0.0%) | 95.1% | 100.0% | 1.8% |
| C_routing_only | 176 | $0.8910 | $4.8954 | 956 ms | 24957 ms | 0.0% | 0 (not measured) | 86.5% | 73.7% | 2.5% |
| D_cache_routing | 127 | $0.6247 | $3.4326 | 929 ms | 24119 ms | 26.9% | 0 (0.0%) | 86.5% | 73.7% | 2.5% |

Quality by split (tuning used the dev split only; see `evaluation/corpus/realistic-v1-splits.json`):

| Mode | Split | Requests | Correct (answerable) | Refusal accuracy | False refusals |
| --- | --- | ---: | ---: | ---: | ---: |
| A_premium_only | dev | 138 | 96.9% | 100.0% | 0.0% |
| A_premium_only | holdout | 44 | 88.2% | 100.0% | 11.8% |
| B_cache_only | dev | 138 | 96.9% | 100.0% | 0.0% |
| B_cache_only | holdout | 44 | 88.2% | 100.0% | 8.8% |
| C_routing_only | dev | 138 | 88.4% | 66.7% | 1.6% |
| C_routing_only | holdout | 44 | 79.4% | 80.0% | 5.9% |
| D_cache_routing | dev | 138 | 88.4% | 66.7% | 1.6% |
| D_cache_routing | holdout | 44 | 79.4% | 80.0% | 5.9% |

Tier counts per mode:

- A_premium_only: {'premium': 178} (errors: 0)
- B_cache_only: {'premium': 130} (errors: 0)
- C_routing_only: {'standard': 157, 'premium': 19} (errors: 2)
- D_cache_routing: {'standard': 114, 'premium': 13} (errors: 2)

## How to read this

- Questions and keyword labels were written by an AI assistant and are not yet human-reviewed; documents describe a fictional company.
- Correctness is a lexical check (all expected keywords present), not a factual judgement.
- Shadow cost = token counts x the price table above. No money was spent in mock, Ollama or dry runs.
- A false hit is a cache hit whose answer was never produced for that question's own group (original + paraphrases).
- Local models cost nothing to run; the shadow cost prices their token counts at hosted list prices, and hosted models would produce different token counts and answers.
- Economy and standard use the same local model in this run.
- This run uses the refusal changes (answer prompt + named-term evidence check), the routing quantity-comparison signal and the corrected cost accounting. It started before the entity rule was added to the semantic-cache guard, so it used the previous guard.
- Retrieval was not re-measured (--skip-retrieval): retrieval code did not change; see the -ollama report for the retrieval comparison.
- Refusal metrics recomputed from the saved records after a scoring fix: failed requests no longer count as refusals.
