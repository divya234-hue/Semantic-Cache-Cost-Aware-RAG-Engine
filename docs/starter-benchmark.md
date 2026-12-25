# Starter benchmark (synthetic, hash embedder)

These were the README's original benchmark results. They use a four-document synthetic corpus and a deterministic hash embedder, so they are reproducibility checks, not quality claims. See [Measured results in the README](../README.md#measured-results) for the harder workload.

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

- [JSON Benchmark Report](../evaluation/reports/5581ea4e-a25b-4870-88db-e87e7659fef1.json)
- [Markdown Benchmark Report](../evaluation/reports/5581ea4e-a25b-4870-88db-e87e7659fef1.md)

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

- [JSON Comparison Report](../evaluation/reports/fa6783c4-dcab-4355-aaa9-daaedb8a978e.json)
- [Markdown Comparison Report](../evaluation/reports/fa6783c4-dcab-4355-aaa9-daaedb8a978e.md)
