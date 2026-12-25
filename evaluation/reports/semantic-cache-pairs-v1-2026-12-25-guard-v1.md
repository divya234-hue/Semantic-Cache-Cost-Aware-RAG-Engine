# Semantic cache threshold report (2026-12-25) — FIRST guard version (superseded)

Kept for transparency: the guard was revised after this run (see the current report). Numbers below are from the first guard version.

- Dataset: `semantic-cache-pairs-v1` (34 paraphrase pairs, 34 near-miss pairs; self-written, labels fixed before measuring)
- Embedding model: `sentence-transformers/all-MiniLM-L6-v2`
- True-hit rate: share of paraphrase pairs that would be served from the cache.
- False-hit rate: share of near-miss pairs that would be served a wrong cached answer.

| Threshold | True hits, no guard | False hits, no guard | True hits, guard | False hits, guard |
| --- | --- | --- | --- | --- |
| 0.80 | 82.4% | 73.5% | 70.6% | 2.9% |
| 0.82 | 79.4% | 67.6% | 67.6% | 2.9% |
| 0.84 | 70.6% | 67.6% | 58.8% | 2.9% |
| 0.86 | 64.7% | 64.7% | 55.9% | 0.0% |
| 0.88 | 58.8% | 55.9% | 50.0% | 0.0% |
| 0.90 | 50.0% | 44.1% | 41.2% | 0.0% |
| 0.92 | 44.1% | 26.5% | 35.3% | 0.0% |
| 0.94 | 29.4% | 23.5% | 23.5% | 0.0% |
| 0.96 | 11.8% | 14.7% | 8.8% | 0.0% |
| 0.98 | 0.0% | 2.9% | 0.0% | 0.0% |

## Recommendation

Lowest-risk threshold with no guarded false hits on this set: **0.86**.
The default in `.env.example` is unchanged; this set is small, so treat it as a guide.

## Near misses the guard cannot catch (similarity >= 0.80)

| Pair | Similarity | Cached | Incoming |
| --- | --- | --- | --- |
| n31 | 0.841 | What is the parental leave policy in Germany? | What is the parental leave policy in France? |

## Paraphrases the guard rejects

| Pair | Similarity | Reasons | Cached | Incoming |
| --- | --- | --- | --- | --- |
| p06 | 0.611 | opposite_qualifiers | How many vacation days do employees get? | What is the annual leave allowance for employees? |
| p13 | 0.975 | opposite_qualifiers | What is the main risk in the migration plan? | What is the biggest risk of the migration plan? |
| p16 | 0.760 | opposite_qualifiers | Is there a dress code? | Do employees have to follow a dress code? |
| p23 | 0.858 | opposite_qualifiers | Who can approve purchases above 5000 dollars? | Who approves purchases of more than $5,000? |
| p26 | 0.946 | opposite_qualifiers | What changed in the last quarter? | What changed during the previous quarter? |
| p31 | 0.921 | opposite_qualifiers | Why did the deployment not finish? | Why didn't the deployment complete? |
