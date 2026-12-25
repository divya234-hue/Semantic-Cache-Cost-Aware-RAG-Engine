# Semantic cache threshold report (2026-12-25)

- Dataset: `semantic-cache-pairs-entities-v1` (8 paraphrase pairs, 24 near-miss pairs; self-written, labels fixed before measuring)
- Embedding model: `sentence-transformers/all-MiniLM-L6-v2`
- True-hit rate: share of paraphrase pairs that would be served from the cache.
- False-hit rate: share of near-miss pairs that would be served a wrong cached answer.

| Threshold | True hits, no guard | False hits, no guard | True hits, guard | False hits, guard |
| --- | --- | --- | --- | --- |
| 0.80 | 100.0% | 12.5% | 100.0% | 12.5% |
| 0.82 | 75.0% | 12.5% | 75.0% | 12.5% |
| 0.84 | 62.5% | 4.2% | 62.5% | 4.2% |
| 0.86 | 37.5% | 4.2% | 37.5% | 4.2% |
| 0.88 | 37.5% | 4.2% | 37.5% | 4.2% |
| 0.90 | 37.5% | 4.2% | 37.5% | 4.2% |
| 0.92 | 25.0% | 0.0% | 25.0% | 0.0% |
| 0.94 | 12.5% | 0.0% | 12.5% | 0.0% |
| 0.96 | 0.0% | 0.0% | 0.0% | 0.0% |
| 0.98 | 0.0% | 0.0% | 0.0% | 0.0% |

## Recommendation

Lowest-risk threshold with no guarded false hits on this set: **0.92**.
The default in `.env.example` is unchanged; this set is small, so treat it as a guide.

## Near misses the guard cannot catch (similarity >= 0.80)

| Pair | Similarity | Cached | Incoming |
| --- | --- | --- | --- |
| ep08 | 0.828 | Which data center hosts customers in Frankfurt? | Which data center hosts customers in Paris? |
| ep04 | 0.916 | How long is the warranty on the Model S scanner? | How long is the warranty on the Model X scanner? |
| ed02 | 0.831 | What is the on-call rotation for the platform team? | What is the on-call rotation for the data team? |

## Paraphrases the guard rejects

| Pair | Similarity | Reasons | Cached | Incoming |
| --- | --- | --- | --- | --- |
