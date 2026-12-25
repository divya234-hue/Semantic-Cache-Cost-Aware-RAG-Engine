# Measured results

[← Back to the README](../README.md)

This page holds the full results, how to reproduce them and every known limitation. The README shows a summary.

All numbers below come from reports generated in this repository on 2026-12-25. Every report records its dataset, models, prices and configuration. Anything not listed here was not measured.

**About the data.** The ablation corpus has 17 self-written documents about a fictional company. Its 135 questions were written by an AI assistant and **have not yet been reviewed by a human** ([review list](../evaluation/corpus/realistic-v1-questions-REVIEW.md)). The question types are factual, near-duplicate facts, paraphrases, multi-document, unanswerable and follow-ups. Correctness is a lexical keyword check, not a factual judgement. The questions are split into dev (101) and held-out (34) groups by a fixed hash ([splits](../evaluation/corpus/realistic-v1-splits.json)). Refusal and routing changes were tuned on dev questions only, but the dev questions are part of the benchmark below, so the all-questions numbers are not independent of that tuning (see [limitations](#full-list-of-limitations)).

## Cost ablation: same 182-request workload, four modes

The workload is the 135 questions plus 47 repeated or paraphrased requests (seed 7): 47 of 182 requests (26%) are deliberate repeats, so the cache has a known share of repeat traffic to catch. Real traffic may repeat more or less often. **No paid API was called.**

> **How to read the cost figures.** Quality (correctness, refusals) comes from **local models** through Ollama: economy and standard `llama3.2` (3.2B), premium `gemma4:e4b`. Cost is a **shadow cost**: those local models' token counts priced at **OpenAI list prices** (gpt-5.4-nano / gpt-5.4-mini / gpt-6.3-astra, [official pricing page](https://developers.openai.com/api/docs/pricing), read 2026-12-25). The prices belong to different, hosted models, so cost and quality in one row do not come from the same models.

Source: [report](../evaluation/reports/ablation-realistic-rag-v1-2026-12-25-ollama-refusal-fix.md), with refusal and routing fixes.

| Mode | Model calls | Shadow cost / 1k requests (local-model tokens × OpenAI list prices) | Cache hit rate | False cache hits | Correct (answerable) | Refusal accuracy (unanswerable) | Wrong refusals (answerable) | p50 / p95 latency |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A: premium only, no cache | 178 | $30.95 | 0% | — | 95.1% | 100% | 2.5% | 6.8 / 19.8 s |
| B: cache only | 130 | $22.64 | 26.4% | 0 | 95.1% | 100% | 1.8% | 8.4 / 19.0 s |
| C: routing only | 176 | $4.90 | 0% | — | 86.5% | 73.7% | 2.5% | 1.0 / 25.0 s |
| D: cache + routing | 127 | $3.43 | 26.9% | 0 | 86.5% | 73.7% | 2.5% | 0.9 / 24.1 s |

**What this shows.**

- **Caching alone (A → B):** 27% lower shadow cost, with no false cache hits and no change in correctness (95.1%). The saving mostly reflects the workload: 47 of the 182 requests (26%) are deliberate repeats or paraphrases of earlier questions, and B served 48 requests (26.4%) from the cache.
- **Caching plus routing combined (A → D):** 89% lower shadow cost, **but** correctness falls from 95.1% to 86.5% and refusal accuracy from 100% to 73.7%. The quality loss comes from routing, not caching: mode C (routing only) has exactly the same correctness, refusal accuracy and wrong-refusal rate as D, and mode B (cache only) has the same correctness as A. In the [failure analysis](../evaluation/reports/ablation-realistic-rag-v1-2026-12-25-ollama-refusal-fix-failures-D_cache_routing.md), 19 of D's 27 failures are the cheaper model answering wrongly or failing to refuse on questions that the router correctly sent to it; none are routing errors. The other 8 are cache replays of a wrong answer (4) and questions that premium also failed (4).
- Whether routing is worth it depends on how good the cheaper tier is. A paid run with hosted models has not been done.

Compared with the [first Ollama run](../evaluation/reports/ablation-realistic-rag-v1-2026-12-25-ollama.md), which was made before the fixes:

| Mode | Run | Correct | Refusal accuracy | Wrong refusals | Shadow cost / 1k (local-model tokens × OpenAI list prices) |
| --- | --- | ---: | ---: | ---: | ---: |
| A | before → after | 98.2% → 95.1% | 94.7% → 100% | 0% → 2.5% | $28.61 → $30.95 |
| D | before → after | 81.6% → 86.5% | 52.6% → 73.7% | 4.3% → 2.5% | $2.32 → $3.43 |

The fixes are the refusal instruction in the answer prompt, the check that named years and identifiers appear in the evidence, and two new routing signals. Part of the cost increase is an accounting fix: the first run did not price model calls that ended in a refusal. The stricter prompt also caused new wrong refusals for premium on two held-out follow-up questions, because the model got the follow-up without the conversation. That is now fixed, but the four-mode run above predates the fix and was not repeated. A [check on the 10 follow-up questions](../evaluation/reports/followup-context-check-realistic-v1-2026-12-25.md) went from 8 to 10 correct in mode A and from 6 to 9 in mode D. Those questions include the held-out ones where the bug was found, so this is not an unseen test.

**Free cost estimate for a paid OpenAI run** ([dry run](../evaluation/reports/ablation-realistic-rag-v1-2026-12-25-dry-run.md); no model called): $4.96 for all four modes at mock token counts. The mock writes far shorter answers than real models; with the token counts the local models produced, the same four modes price at $9.82 (first run) and $11.27 (corrected run). Those are list-price estimates, not a quote. Quality would come from the hosted models and was not measured.

## Retrieval strategies (120 labelled questions, document-level labels)

Source: [report](../evaluation/reports/ablation-realistic-rag-v1-2026-12-25-mock.md) (retrieval does not depend on the answer model; latencies are from that run).

| Strategy | Recall@1 | Recall@3 | MRR | p50 latency |
| --- | ---: | ---: | ---: | ---: |
| Dense (all-MiniLM-L6-v2) | 75.8% | 97.1% | 0.884 | 16 ms |
| BM25 | 86.7% | 100% | 0.954 | 4 ms |
| Hybrid (RRF) | 82.1% | 100% | 0.932 | 21 ms |
| Hybrid + cross-encoder reranker | 94.2% | 99.6% | 0.996 | 991 ms |

## Semantic cache threshold and guard

The pairs are self-written, and the labels were fixed before measuring. False hits are near-miss pairs that would be served a wrong cached answer; true hits are paraphrases served correctly.

| Pair set | Pairs (paraphrase / near miss) | Threshold | True hits, no guard | False hits, no guard | True hits, guard | False hits, guard |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| [Main](../evaluation/reports/semantic-cache-pairs-v1-2026-12-25.md) | 34 / 34 | 0.86 | 64.7% | 64.7% | 64.7% | 0.0% |
| Main | 34 / 34 | 0.90 (default) | 50.0% | 44.1% | 50.0% | 0.0% |
| [Held-out](../evaluation/reports/semantic-cache-pairs-holdout-v1-2026-12-25.md) | 12 / 12 | 0.90 | 41.7% | 25.0% | 33.3% | 0.0% |
| [Entities, dev](../evaluation/reports/semantic-cache-pairs-entities-v1-2026-12-25.md) | 8 / 24 | 0.86 and 0.90 | 37.5% | 4.2% | 37.5% | 0.0% |
| [Entities, held-out](../evaluation/reports/semantic-cache-pairs-entities-holdout-v1-2026-12-25.md) | 4 / 12 | 0.86 | 25.0% | 16.7% | 25.0% | 0.0% |
| Entities, held-out | 4 / 12 | 0.90 | 25.0% | 0.0% | 25.0% | 0.0% |

The entity pairs differ only by a person's name, a place, a product or a department. Before the entity rule was added, the guard caught none of them: its false-hit rate equalled the no-guard rate ([before](../evaluation/reports/semantic-cache-pairs-entities-v1-2026-12-25-before-entity-guard.md)). The rule was written against the dev entity pairs and checked on the held-out ones. Without the guard, no threshold separates paraphrases from near misses. The default stays at 0.90.

## Model routing (46 labelled queries)

Source: [report](../evaluation/reports/routing-queries-v1-2026-12-25.md).

| Split | Previous keyword router | Scored router |
| --- | ---: | ---: |
| Dev (30) | 43.3% | 96.7% |
| Held-out (16) | 50.0% | 87.5% |

The scorer was tuned on the dev split only. The two signals added later (arithmetic over two facts, and a follow-on question after a preposition) left both numbers unchanged.

## Why the economy tier is never chosen

Source: [context-quality report](../evaluation/reports/context-quality-realistic-v1-dev-2026-12-25.md) (dev split only).

- **Unreachable threshold:** context quality (the mean dense score of the top three chunks) has a median of 0.35 on dev questions; only 5 of 100 reach the default threshold of 0.6.
- **Not a safety signal:** a higher score does not mean better retrieval here. On simple questions, the share whose top-ranked document is correct falls from 82% at ≥0.25 to 33% at ≥0.60. Unanswerable questions score higher (median 0.44) than answerable ones (0.35).
- **Two extra point blockers:** of the 55 simple dev questions, all 55 get a `multi_document_context` point and 51 a `weak_context` point. `multi_document_context` fires because each document in this corpus is one chunk, so the top five chunks always come from five documents. Economy needs zero points, so it stays unreachable whatever the threshold.

The default is unchanged.

## Reproduce the results

Run from the repository root.

```powershell
python -m pytest
ruff check backend tests
cd frontend; npm test; npm run lint; npm run build; cd ..

python -m backend.app.services.semantic_cache_eval            # threshold study
python -m backend.app.services.routing_eval                   # routing accuracy
python -m backend.app.services.ablation --provider mock       # cost ablation, free
python -m backend.app.services.ablation --provider ollama     # local models, free
python -m backend.app.services.ablation --provider openai --dry-run   # cost estimate only
python -m backend.app.services.ablation_failures evaluation/reports/<report>.json --mode D_cache_routing
python -m backend.app.services.context_quality_eval           # context-quality distribution, dev split
```

A paid ablation run refuses to start unless you pass both `--confirm-paid` and `--max-cost-usd`. The cap is checked after every request.

## Full list of limitations

- **Questions not yet reviewed by a human:** the ablation questions were written by an AI assistant. Correctness is a lexical check.
- **Refusals depend on the model:** the retrieval pipeline alone refuses few unanswerable questions (15.8% in the mock run, where only retrieval scores can trigger a refusal). With the current prompt and evidence check, refusal accuracy is 100% when every question goes to `gemma4:e4b` and 73.7% when routing sends most traffic to `llama3.2`. Unanswerable questions score *higher* in dense retrieval than answerable ones on this corpus (dev median 0.44 vs 0.35), so retrieval confidence alone cannot detect them.
- **Tuned on benchmark questions:** the answerability check and two routing signals were designed after looking at failures in this benchmark, and checked on the dev split only. The dev questions are part of the full-benchmark numbers above, so those numbers are optimistic. The held-out split (34 questions) is the fairer measure, but it is small and contains no multi-document questions.
- **Follow-up detection is a word list:** a follow-up gets the earlier turns only when it refers back ("that plan", "what about") or opens with a joining word ("And in the following year?"). Other follow-ups are answered, and may be cached, as standalone questions. The fix was made after seeing held-out failures, so those held-out follow-ups are no longer unseen.
- **Two provider errors:** in modes C and D, two unanswerable questions ended in a provider error from the local model. They count as failures, not refusals.
- **Economy tier never chosen:** see [above](#why-the-economy-tier-is-never-chosen). A dev-split proposal of `ROUTING_MIN_CONTEXT_QUALITY=0.25` is in the [context-quality report](../evaluation/reports/context-quality-realistic-v1-dev-2026-12-25.md); it is not applied, and it would not help until the `multi_document_context` signal is fixed for one-chunk documents.
- **No paid provider run yet:** answer quality per tier with hosted models was not measured. The local run used a 3.2B model as the cheaper tier. Hosted requests are capped at `PROVIDER_MAX_OUTPUT_TOKENS` (default 2048; OpenAI counts reasoning tokens toward it), and the cost estimate still assumes 256 output tokens.
- **The guard is strict on purpose:** number words count as numbers, so "What's the hotel limit for one night?" misses the cached "What is the hotel limit per night?". The name, place and product rule relies on capital letters in the new question, so it misses a lower-case name ("access for maria") and can reject a paraphrase that capitalizes an ordinary word. A missed paraphrase costs one model call; a wrong hit serves a wrong answer.
- **Single-instance design:** SQLite, process-local rate limiting, and embedded Qdrant for local development (compose uses a Qdrant server). No PostgreSQL, centralized monitoring, backups or load testing.
- **Basic authentication only:** no SSO, MFA, email verification, password reset or key rotation.
- **Limited document handling:** no OCR for scanned PDFs and no antivirus scanning. BM25 scans the tenant's stored chunks instead of a persistent lexical index.
- **Prototype only:** no independent security audit.
