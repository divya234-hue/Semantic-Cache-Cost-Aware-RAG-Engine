# Semantic cache threshold report (2026-12-25)

- Dataset: `semantic-cache-pairs-holdout-v1` (12 paraphrase pairs, 12 near-miss pairs; self-written, labels fixed before measuring)
- Embedding model: `sentence-transformers/all-MiniLM-L6-v2`
- True-hit rate: share of paraphrase pairs that would be served from the cache.
- False-hit rate: share of near-miss pairs that would be served a wrong cached answer.

| Threshold | True hits, no guard | False hits, no guard | True hits, guard | False hits, guard |
| --- | --- | --- | --- | --- |
| 0.80 | 75.0% | 66.7% | 66.7% | 0.0% |
| 0.82 | 66.7% | 58.3% | 58.3% | 0.0% |
| 0.84 | 66.7% | 58.3% | 58.3% | 0.0% |
| 0.86 | 50.0% | 50.0% | 41.7% | 0.0% |
| 0.88 | 50.0% | 41.7% | 41.7% | 0.0% |
| 0.90 | 41.7% | 25.0% | 33.3% | 0.0% |
| 0.92 | 25.0% | 25.0% | 25.0% | 0.0% |
| 0.94 | 25.0% | 16.7% | 25.0% | 0.0% |
| 0.96 | 8.3% | 8.3% | 8.3% | 0.0% |
| 0.98 | 8.3% | 0.0% | 8.3% | 0.0% |

## Recommendation

Lowest-risk threshold with no guarded false hits on this set: **0.80**.
The default in `.env.example` is unchanged; this set is small, so treat it as a guide.

## Near misses the guard cannot catch (similarity >= 0.80)

| Pair | Similarity | Cached | Incoming |
| --- | --- | --- | --- |

## Paraphrases the guard rejects

| Pair | Similarity | Reasons | Cached | Incoming |
| --- | --- | --- | --- | --- |
| h-p11 | 0.906 | numbers_differ | What is included in the 14 day trial? | What does the fourteen day trial include? |
