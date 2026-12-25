# Context quality on the realistic-v1 dev split (2026-12-25)

- Embedding model: `sentence-transformers/all-MiniLM-L6-v2`; context quality = mean dense score of the top three chunks given to the model.
- Dev questions routed: 100 (refused before routing: 1). The held-out split was not used.
- Tiers under the current defaults (`ROUTING_MIN_CONTEXT_QUALITY=0.6`): {'economy': 0, 'standard': 87, 'premium': 13}.

## Distribution

| Questions | n | min | p10 | p25 | median | p75 | p90 | max |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| all | 100 | 0.142 | 0.262 | 0.301 | 0.351 | 0.441 | 0.547 | 0.687 |
| answerable | 93 | 0.184 | 0.264 | 0.301 | 0.348 | 0.435 | 0.547 | 0.687 |
| unanswerable | 7 | 0.142 | 0.246 | 0.383 | 0.443 | 0.513 | 0.513 | 0.659 |

## Does higher quality mean the right document was retrieved?

| Context quality | Questions | Top-ranked document correct (answerable) |
| --- | ---: | ---: |
| 0.00–0.25 | 7 | 5/5 (100%) |
| 0.25–0.30 | 17 | 16/17 (94%) |
| 0.30–0.35 | 25 | 23/25 (92%) |
| 0.35–0.40 | 19 | 17/18 (94%) |
| 0.40–0.45 | 8 | 6/7 (86%) |
| 0.45–0.50 | 3 | 1/2 (50%) |
| 0.50–0.55 | 11 | 10/10 (100%) |
| 0.55–0.60 | 5 | 3/5 (60%) |
| 0.60–1.00 | 5 | 2/4 (50%) |

## Threshold sweep over the 55 simple questions (simple intent, at most 12 words)

| Threshold | Admitted | Share of dev | Top-ranked document correct | Unanswerable admitted |
| ---: | ---: | ---: | ---: | ---: |
| 0.00 | 55 | 55% | 40/48 (83%) | 7 |
| 0.25 | 50 | 50% | 37/45 (82%) | 5 |
| 0.30 | 42 | 42% | 30/37 (81%) | 5 |
| 0.35 | 25 | 25% | 15/20 (75%) | 5 |
| 0.40 | 19 | 19% | 11/15 (73%) | 4 |
| 0.45 | 17 | 17% | 10/14 (71%) | 3 |
| 0.50 | 14 | 14% | 9/12 (75%) | 2 |
| 0.55 | 6 | 6% | 2/5 (40%) | 1 |
| 0.60 | 4 | 4% | 1/3 (33%) | 1 |

## Complexity signals on those simple questions

Economy also needs zero complexity points. Signals counted on the simple questions:

- `multi_document_context`: 55
- `weak_context`: 51
