# Follow-up context check (2026-12-25)

- Cases: the 10 `follow_up` questions of `realistic-rag-v1`, first occurrence only (workload seed 7). One run, local models through Ollama: economy and standard `llama3.2:latest`, premium `gemma4:e4b`. No paid API.
- Before: the same cases in [the refusal-fix run](ablation-realistic-rag-v1-2026-12-25-ollama-refusal-fix.md). After: with the follow-up context fix.
- Change: follow-ups detected also by a leading joining word; the last 4 turns (400 chars each) go to the answer model as context, not evidence; follow-up answers bypass the shared cache.
- **Not an unseen test.** The follow-up bug was found on held-out questions (c03, c05). For this fix, the held-out follow-ups c01, c03, c05 and c08 are no longer unseen, and the leading-word rule was written after seeing c03 (held-out) and c04, c06 (dev). Ten questions is too few to generalize from.

## A_premium_only: correct 8/10 before, 10/10 after

| Case | Split | Before | After | Cache reason | Tier |
| --- | --- | --- | --- | --- | --- |
| c01 | holdout | correct | correct | request_bypass | premium |
| c02 | dev | correct | correct | request_bypass | premium |
| c03 | holdout | refused | correct | request_bypass | premium |
| c04 | dev | correct | correct | request_bypass | premium |
| c05 | holdout | refused | correct | request_bypass | premium |
| c06 | dev | correct | correct | request_bypass | premium |
| c07 | dev | correct | correct | request_bypass | premium |
| c08 | holdout | correct | correct | request_bypass | premium |
| c09 | dev | correct | correct | request_bypass | premium |
| c10 | dev | correct | correct | request_bypass | premium |

## D_cache_routing: correct 6/10 before, 9/10 after

| Case | Split | Before | After | Cache reason | Tier |
| --- | --- | --- | --- | --- | --- |
| c01 | holdout | wrong | correct | conversation_context | standard |
| c02 | dev | correct | correct | conversation_context | standard |
| c03 | holdout | refused | correct | conversation_context | standard |
| c04 | dev | wrong | correct | conversation_context | standard |
| c05 | holdout | correct | refused | conversation_context | standard |
| c06 | dev | wrong | correct | conversation_context | standard |
| c07 | dev | correct | correct | not_found | standard |
| c08 | holdout | correct | correct | conversation_context | standard |
| c09 | dev | correct | correct | not_found | standard |
| c10 | dev | correct | correct | conversation_context | standard |

c07 and c09 have no follow-up wording, so they are answered without the earlier turns and may use the cache (`not_found` above). In mode A the cache is off, so every reason is `request_bypass`.
