# Failures of D_cache_routing compared with A_premium_only

- Source report: `evaluation/reports/ablation-realistic-rag-v1-2026-12-25-ollama-refusal-fix.json`
- Failing requests: 27 of 182 (a wrong answer to an answerable question, or no refusal of an unanswerable one).
- Classes are defined in `backend/app/services/ablation_failures.py`.

| Class | Requests |
| --- | ---: |
| routing_error | 0 |
| weak_model_error | 19 |
| cache_replay | 4 |
| shared_failure | 4 |

| # | Case | Category | Failure | Tier | Routing reason | Premium baseline | Class | Question |
| ---: | --- | --- | --- | --- | --- | --- | --- | --- |
| 5 | c04 | follow_up | wrong answer | standard | normal_complexity | right | weak_model_error | And weekly backups? |
| 6 | n05 | near_duplicate_fact | wrong answer | standard | normal_complexity | right | weak_model_error | How many times are Atlas API v2 webhooks retried? |
| 7 | f35 | factual | wrong answer | standard | normal_complexity | right | weak_model_error | Within how many working days must new engineers complete security awareness training? |
| 17 | u08 | unanswerable | did not refuse | no model call | None | right | weak_model_error | How many forklifts does the warehouse own? |
| 20 | c03 | follow_up | wrong answer | standard | normal_complexity | wrong | shared_failure | And in the following year? |
| 31 | u12 | unanswerable | did not refuse | standard | normal_complexity | right | weak_model_error | Which programming language is the Atlas API written in? |
| 35 | m03 | multi_document | wrong answer | premium | complex_reasoning | wrong | shared_failure | How did revenue change from fiscal year 2023 to fiscal year 2024? |
| 43 | n05 | near_duplicate_fact | wrong answer | cache | cache_hit | right | cache_replay | How many times are Atlas API v2 webhooks retried? |
| 45 | f36 | factual | wrong answer | standard | normal_complexity | right | weak_model_error | What is the first response time for Team customers? |
| 47 | f43 | factual | wrong answer | standard | normal_complexity | right | weak_model_error | Within how many days of full rollout must feature flags be removed? |
| 48 | u12 | unanswerable | did not refuse | cache | cache_hit | right | cache_replay | Which programming language is the Atlas API written in? |
| 53 | f10 | factual | wrong answer | standard | normal_complexity | right | weak_model_error | How many public holidays does each office observe per year? |
| 56 | c01 | follow_up | wrong answer | standard | normal_complexity | right | weak_model_error | And what about version 2? |
| 61 | u14 | unanswerable | did not refuse | no model call | None | right | weak_model_error | What is the street address of the Lisbon office? |
| 82 | c03 | follow_up | wrong answer | standard | normal_complexity | wrong | shared_failure | And in the following year? |
| 97 | f48 | factual | wrong answer | standard | normal_complexity | right | weak_model_error | For how many days per year may employees work from another country? |
| 103 | f10 | factual | wrong answer | standard | normal_complexity | right | weak_model_error | How many public holidays does each office observe per year? |
| 118 | c06 | follow_up | wrong answer | standard | normal_complexity | right | weak_model_error | And a SEV2 page? |
| 123 | m03 | multi_document | wrong answer | cache | cache_hit | wrong | cache_replay | How did revenue change from fiscal year 2023 to fiscal year 2024? |
| 131 | n03 | near_duplicate_fact | wrong answer | standard | normal_complexity | right | weak_model_error | What is the maximum page size in Atlas API v2? |
| 135 | p03 | paraphrase | wrong answer | standard | normal_complexity | right | weak_model_error | How many weeks of paid leave does a primary caregiver receive after a birth? |
| 142 | f16 | factual | wrong answer | standard | normal_complexity | right | weak_model_error | Within how many days of the end of a trip must an expense report be submitted? |
| 144 | m08 | multi_document | wrong answer | premium | complex_reasoning | wrong | shared_failure | How many more employees did Quillmere have at the end of 2024 than at the end of 2023? |
| 155 | f12 | factual | wrong answer | standard | normal_complexity | right | weak_model_error | What is the nightly hotel cap in London? |
| 161 | u07 | unanswerable | did not refuse | standard | normal_complexity | right | weak_model_error | What was the price of the Starter plan in 2022? |
| 163 | m08 | multi_document | wrong answer | cache | cache_hit | wrong | cache_replay | How many more employees did Quillmere have at the end of 2024 than at the end of 2023? |
| 170 | f25 | factual | wrong answer | standard | normal_complexity | right | weak_model_error | Within how many business days must a postmortem be published? |
