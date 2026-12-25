# Semantic cache threshold report (2026-12-25)

- Dataset: `semantic-cache-pairs-entities-holdout-v1` (4 paraphrase pairs, 12 near-miss pairs; self-written, labels fixed before measuring)
- Embedding model: `sentence-transformers/all-MiniLM-L6-v2`
- True-hit rate: share of paraphrase pairs that would be served from the cache.
- False-hit rate: share of near-miss pairs that would be served a wrong cached answer.

| Threshold | True hits, no guard | False hits, no guard | True hits, guard | False hits, guard |
| --- | --- | --- | --- | --- |
| 0.80 | 100.0% | 33.3% | 100.0% | 33.3% |
| 0.82 | 100.0% | 33.3% | 100.0% | 33.3% |
| 0.84 | 75.0% | 25.0% | 75.0% | 25.0% |
| 0.86 | 25.0% | 16.7% | 25.0% | 16.7% |
| 0.88 | 25.0% | 0.0% | 25.0% | 0.0% |
| 0.90 | 25.0% | 0.0% | 25.0% | 0.0% |
| 0.92 | 25.0% | 0.0% | 25.0% | 0.0% |
| 0.94 | 0.0% | 0.0% | 0.0% | 0.0% |
| 0.96 | 0.0% | 0.0% | 0.0% | 0.0% |
| 0.98 | 0.0% | 0.0% | 0.0% | 0.0% |

## Recommendation

Lowest-risk threshold with no guarded false hits on this set: **0.88**.
The default in `.env.example` is unchanged; this set is small, so treat it as a guide.

## Near misses the guard cannot catch (similarity >= 0.80)

| Pair | Similarity | Cached | Incoming |
| --- | --- | --- | --- |
| ep03 | 0.852 | Which public holidays apply to staff in Canada? | Which public holidays apply to staff in Australia? |
| ep06 | 0.822 | What is the parental leave policy in Sweden? | What is the parental leave policy in Italy? |
| ep09 | 0.875 | How much is the commuter subsidy in London? | How much is the commuter subsidy in Manchester? |
| ed03 | 0.873 | What is the training budget for the sales department? | What is the training budget for the marketing department? |

## Paraphrases the guard rejects

| Pair | Similarity | Reasons | Cached | Incoming |
| --- | --- | --- | --- | --- |
