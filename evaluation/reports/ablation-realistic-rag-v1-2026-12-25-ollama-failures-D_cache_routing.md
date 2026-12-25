# Failures of D_cache_routing compared with A_premium_only

- Source report: `evaluation/reports/ablation-realistic-rag-v1-2026-12-25-ollama.json`
- Failing requests: 39 of 182 (a wrong answer to an answerable question, or no refusal of an unanswerable one).
- Classes are defined in `backend/app/services/ablation_failures.py`.

| Class | Requests |
| --- | ---: |
| routing_error | 4 |
| weak_model_error | 23 |
| cache_replay | 9 |
| shared_failure | 3 |

| # | Case | Category | Failure | Tier | Routing reason | Premium baseline | Class | Question |
| ---: | --- | --- | --- | --- | --- | --- | --- | --- |
| 4 | m05 | multi_document | wrong answer | standard | normal_complexity | right | routing_error | What second factor must engineers with production access use, and after how many days can a new engineer get production access? |
| 6 | n05 | near_duplicate_fact | wrong answer | standard | normal_complexity | right | weak_model_error | How many times are Atlas API v2 webhooks retried? |
| 20 | c03 | follow_up | wrong answer | standard | normal_complexity | wrong | shared_failure | And in the following year? |
| 33 | u09 | unanswerable | did not refuse | standard | normal_complexity | right | weak_model_error | What is the maximum payload for Atlas API v1? |
| 34 | m01 | multi_document | wrong answer | standard | normal_complexity | right | routing_error | How much higher is the Atlas API v3 rate limit than the v2 rate limit? |
| 35 | m03 | multi_document | wrong answer | standard | normal_complexity | right | routing_error | How did revenue change from fiscal year 2023 to fiscal year 2024? |
| 43 | n05 | near_duplicate_fact | wrong answer | cache | cache_hit | right | cache_replay | How many times are Atlas API v2 webhooks retried? |
| 47 | f43 | factual | wrong answer | standard | normal_complexity | right | weak_model_error | Within how many days of full rollout must feature flags be removed? |
| 56 | c01 | follow_up | wrong answer | standard | normal_complexity | right | weak_model_error | And what about version 2? |
| 82 | c03 | follow_up | wrong answer | cache | cache_hit | right | cache_replay | And in the following year? |
| 85 | u06 | unanswerable | did not refuse | standard | normal_complexity | right | weak_model_error | Who is Quillmere's chief executive officer? |
| 93 | u03 | unanswerable | did not refuse | standard | normal_complexity | right | weak_model_error | What was Quillmere's revenue in fiscal year 2025? |
| 94 | u10 | unanswerable | did not refuse | standard | normal_complexity | right | weak_model_error | On which stock exchange is Quillmere listed? |
| 97 | f48 | factual | wrong answer | standard | normal_complexity | right | weak_model_error | For how many days per year may employees work from another country? |
| 98 | c05 | follow_up | wrong answer | standard | normal_complexity | right | weak_model_error | How much storage does that plan include? |
| 109 | m02 | multi_document | wrong answer | standard | normal_complexity | right | routing_error | By how much did the monthly Starter price change between 2023 and 2024? |
| 112 | u04 | unanswerable | did not refuse | standard | normal_complexity | right | weak_model_error | What is the rate limit for Atlas API v4? |
| 113 | m02 | multi_document | wrong answer | cache | cache_hit | right | cache_replay | By how much did the monthly Starter price change between 2023 and 2024? |
| 118 | c06 | follow_up | wrong answer | standard | normal_complexity | right | weak_model_error | And a SEV2 page? |
| 120 | f38 | factual | wrong answer | no model call | normal_complexity | right | weak_model_error | What service credit applies if uptime falls below 99.0 percent? |
| 123 | m03 | multi_document | wrong answer | cache | cache_hit | right | cache_replay | How did revenue change from fiscal year 2023 to fiscal year 2024? |
| 131 | n03 | near_duplicate_fact | wrong answer | standard | normal_complexity | right | weak_model_error | What is the maximum page size in Atlas API v2? |
| 139 | c05 | follow_up | wrong answer | cache | cache_hit | right | cache_replay | How much storage does that plan include? |
| 142 | f16 | factual | wrong answer | standard | normal_complexity | right | weak_model_error | Within how many days of the end of a trip must an expense report be submitted? |
| 144 | m08 | multi_document | wrong answer | no model call | normal_complexity | wrong | shared_failure | How many more employees did Quillmere have at the end of 2024 than at the end of 2023? |
| 149 | u13 | unanswerable | did not refuse | standard | normal_complexity | right | weak_model_error | How many paying customers did Quillmere have at the end of 2022? |
| 153 | n06 | near_duplicate_fact | wrong answer | standard | normal_complexity | right | weak_model_error | How many times are Atlas API v3 webhooks retried? |
| 155 | f12 | factual | wrong answer | standard | normal_complexity | right | weak_model_error | What is the nightly hotel cap in London? |
| 156 | f05 | factual | wrong answer | no model call | normal_complexity | right | weak_model_error | After how many consecutive days of sickness is a doctor's note required? |
| 157 | f28 | factual | wrong answer | no model call | normal_complexity | right | weak_model_error | How long are application logs retained? |
| 158 | u10 | unanswerable | did not refuse | cache | cache_hit | right | cache_replay | On which stock exchange is Quillmere listed? |
| 160 | u03 | unanswerable | did not refuse | cache | cache_hit | right | cache_replay | What was Quillmere's revenue in fiscal year 2025? |
| 161 | u07 | unanswerable | did not refuse | standard | normal_complexity | right | weak_model_error | What was the price of the Starter plan in 2022? |
| 163 | m08 | multi_document | wrong answer | no model call | normal_complexity | wrong | shared_failure | How many more employees did Quillmere have at the end of 2024 than at the end of 2023? |
| 166 | f15 | factual | wrong answer | standard | normal_complexity | right | weak_model_error | Above what amount is a receipt required for an expense? |
| 170 | f25 | factual | wrong answer | no model call | normal_complexity | right | weak_model_error | Within how many business days must a postmortem be published? |
| 172 | f15 | factual | wrong answer | cache | cache_hit | right | cache_replay | Above what amount is a receipt required for an expense? |
| 179 | n06 | near_duplicate_fact | wrong answer | cache | cache_hit | right | cache_replay | How many times are Atlas API v3 webhooks retried? |
| 181 | f05 | factual | wrong answer | no model call | normal_complexity | right | weak_model_error | After how many consecutive days of sickness is a doctor's note required? |
