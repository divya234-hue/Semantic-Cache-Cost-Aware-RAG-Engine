# Semantic cache threshold report (2026-12-25)

- Dataset: `semantic-cache-pairs-v1` (34 paraphrase pairs, 34 near-miss pairs; self-written, labels fixed before measuring)
- Embedding model: `sentence-transformers/all-MiniLM-L6-v2`
- True-hit rate: share of paraphrase pairs that would be served from the cache.
- False-hit rate: share of near-miss pairs that would be served a wrong cached answer.

| Threshold | True hits, no guard | False hits, no guard | True hits, guard | False hits, guard |
| --- | --- | --- | --- | --- |
| 0.80 | 82.4% | 73.5% | 82.4% | 0.0% |
| 0.82 | 79.4% | 67.6% | 79.4% | 0.0% |
| 0.84 | 70.6% | 67.6% | 70.6% | 0.0% |
| 0.86 | 64.7% | 64.7% | 64.7% | 0.0% |
| 0.88 | 58.8% | 55.9% | 58.8% | 0.0% |
| 0.90 | 50.0% | 44.1% | 50.0% | 0.0% |
| 0.92 | 44.1% | 26.5% | 44.1% | 0.0% |
| 0.94 | 29.4% | 23.5% | 29.4% | 0.0% |
| 0.96 | 11.8% | 14.7% | 11.8% | 0.0% |
| 0.98 | 0.0% | 2.9% | 0.0% | 0.0% |

## Recommendation

Lowest-risk threshold with no guarded false hits on this set: **0.80**.
The default in `.env.example` is unchanged; this set is small, so treat it as a guide.

## Near misses the guard cannot catch (similarity >= 0.80)

| Pair | Similarity | Cached | Incoming |
| --- | --- | --- | --- |

## Paraphrases the guard rejects

| Pair | Similarity | Reasons | Cached | Incoming |
| --- | --- | --- | --- | --- |
