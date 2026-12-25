# Review list: realistic-v1 questions (AI-generated)

Every question below has `provenance: ai_generated`. They were written by an AI assistant on 2026-12-25 and have **not been reviewed by a human**. For each row, check that the question is fair, that the expected keywords are the right answer in the cited documents, and that unanswerable questions really are not answered by any document. Then change `provenance` to `human_reviewed` in `realistic-v1-questions.json` (and rerun `python -m backend.app.services.ablation --write-dataset` to refresh the registry copy).

`|` separates acceptable alternatives. Follow-ups show the earlier turn they depend on.

## factual (48)

| ID | Question | Expected keywords | Documents | Notes |
| --- | --- | --- | --- | --- |
| f01 | How many days of paid annual leave do full-time employees get? | 24 | leave-policy |  |
| f02 | How many unused annual leave days can be carried over into the next year? | 5 | leave-policy |  |
| f03 | By what date must carried-over leave days be used? | 31 March | leave-policy |  |
| f04 | How many days of paid sick leave do employees receive per year? | 10 | leave-policy |  |
| f05 | After how many consecutive days of sickness is a doctor's note required? | 3 | leave-policy |  |
| f06 | How long is paid parental leave for the primary caregiver? | 20 weeks | leave-policy |  |
| f07 | How long is paid parental leave for the secondary caregiver? | 6 weeks | leave-policy |  |
| f08 | How much continuous service is needed before an employee is eligible for paid parental leave? | 6 months | leave-policy |  |
| f09 | How many days of bereavement leave are given for an immediate family member? | 5 | leave-policy |  |
| f10 | How many public holidays does each office observe per year? | 11 | leave-policy |  |
| f11 | What is the nightly hotel cap in standard cities? | 180 | travel-expense-policy |  |
| f12 | What is the nightly hotel cap in London? | 260 | travel-expense-policy |  |
| f13 | What is the meal per diem for international trips? | 85 | travel-expense-policy |  |
| f14 | What is the reimbursement rate for using a personal car? | 0.62 | travel-expense-policy |  |
| f15 | Above what amount is a receipt required for an expense? | 25 | travel-expense-policy |  |
| f16 | Within how many days of the end of a trip must an expense report be submitted? | 30 days | travel-expense-policy |  |
| f17 | Who must approve business class flights? | Chief Financial Officer\|CFO | travel-expense-policy |  |
| f18 | What is the minimum password length? | 14 | access-security-standard |  |
| f19 | After how many failed sign-in attempts is an account locked? | 8 | access-security-standard |  |
| f20 | How long does a just-in-time production access grant last? | 4 hours | access-security-standard |  |
| f21 | How quickly must access be revoked when employment ends? | 1 hour | access-security-standard |  |
| f22 | Since when have SMS codes not been accepted as an MFA factor? | 2024 | access-security-standard |  |
| f23 | Within how many minutes must a SEV1 page be acknowledged? | 5 minutes | incident-response-runbook |  |
| f24 | How often must the status page be updated during a SEV1? | 30 minutes | incident-response-runbook |  |
| f25 | Within how many business days must a postmortem be published? | 5 business days | incident-response-runbook |  |
| f26 | Within how many hours must affected customers be notified of a data breach? | 72 | incident-response-runbook |  |
| f27 | When does the weekly on-call handover happen? | Monday, 10:00 | incident-response-runbook |  |
| f28 | How long are application logs retained? | 30 days | data-retention-policy |  |
| f29 | How long are security audit logs retained? | 400 days | data-retention-policy |  |
| f30 | How long are daily backups kept? | 35 days | data-retention-policy |  |
| f31 | Where is data for European Union customers stored? | Frankfurt | data-retention-policy |  |
| f32 | How long are support tickets retained after they are closed? | 3 years | data-retention-policy |  |
| f33 | What command starts the local development environment? | qm dev up | engineering-onboarding |  |
| f34 | How many approving reviews does a change to a service need? | 2 | engineering-onboarding |  |
| f35 | Within how many working days must new engineers complete security awareness training? | 3 | engineering-onboarding |  |
| f36 | What is the first response time for Team customers? | 8 business hours | support-sla |  |
| f37 | What is the monthly uptime commitment for Enterprise? | 99.95 | support-sla |  |
| f38 | What service credit applies if uptime falls below 99.0 percent? | 25 | support-sla |  |
| f39 | What is the indoor speed limit for forklifts? | 8 km/h | warehouse-safety |  |
| f40 | What is the maximum manual lift per person? | 23 kg | warehouse-safety |  |
| f41 | When is the code freeze for the weekly release? | Monday, 12:00 | release-process |  |
| f42 | What error rate triggers an automatic rollback? | 2 percent\|2% | release-process |  |
| f43 | Within how many days of full rollout must feature flags be removed? | 90 days | release-process |  |
| f44 | Above what amount do purchases need three competitive quotes? | 10,000 | procurement-policy |  |
| f45 | What are the standard vendor payment terms? | 45 | procurement-policy |  |
| f46 | How much is the one-time home office stipend? | 600 | remote-work-policy |  |
| f47 | What are the core collaboration hours? | 10:00, 15:00 | remote-work-policy |  |
| f48 | For how many days per year may employees work from another country? | 30 days | remote-work-policy |  |

## near_duplicate_fact (24)

| ID | Question | Expected keywords | Documents | Notes |
| --- | --- | --- | --- | --- |
| n01 | What is the rate limit for Atlas API v2? | 600 | atlas-api-v2 |  |
| n02 | What is the rate limit for Atlas API v3? | 1,200 | atlas-api-v3 |  |
| n03 | What is the maximum page size in Atlas API v2? | 100 | atlas-api-v2 |  |
| n04 | What is the maximum page size in Atlas API v3? | 500 | atlas-api-v3 |  |
| n05 | How many times are Atlas API v2 webhooks retried? | 3 times | atlas-api-v2 |  |
| n06 | How many times are Atlas API v3 webhooks retried? | 8 | atlas-api-v3 |  |
| n07 | What is the maximum request payload in Atlas API v2? | 5 MB | atlas-api-v2 |  |
| n08 | What is the maximum request payload in Atlas API v3? | 20 MB | atlas-api-v3 |  |
| n09 | What was the monthly price of the Starter plan in 2023? | 19 | pricing-2023 |  |
| n10 | What is the monthly price of the Starter plan in 2024? | 24 | pricing-2024 |  |
| n11 | What was the monthly price of the Team plan in 2023? | 49 | pricing-2023 |  |
| n12 | What is the monthly price of the Team plan in 2024? | 59 | pricing-2024 |  |
| n13 | How long was the free trial in 2023? | 14 | pricing-2023 |  |
| n14 | How long is the free trial in 2024? | 30 | pricing-2024 |  |
| n15 | What was the minimum number of Enterprise seats in 2023? | 50 | pricing-2023 |  |
| n16 | What is the minimum number of Enterprise seats in 2024? | 25 | pricing-2024 |  |
| n17 | What was Quillmere's revenue in fiscal year 2023? | 48.2 | annual-report-fy2023 |  |
| n18 | What was Quillmere's revenue in fiscal year 2024? | 61.7 | annual-report-fy2024 |  |
| n19 | What was Quillmere's headcount at the end of 2023? | 412 | annual-report-fy2023 |  |
| n20 | What was Quillmere's headcount at the end of 2024? | 486 | annual-report-fy2024 |  |
| n21 | What was the gross margin in fiscal year 2023? | 71 | annual-report-fy2023 |  |
| n22 | What was the gross margin in fiscal year 2024? | 74 | annual-report-fy2024 |  |
| n23 | Was single sign-on included in the Team plan in 2023? | not\|no | pricing-2023 |  |
| n24 | Is single sign-on included in the Team plan in 2024? | included\|yes | pricing-2024 |  |

## paraphrase (26)

| ID | Question | Expected keywords | Documents | Notes |
| --- | --- | --- | --- | --- |
| p01 | What's the yearly vacation allowance for a full-time Quillmere employee? | 24 | leave-policy | paraphrase of f01 |
| p02 | How much paid sick time do staff get each year? | 10 | leave-policy | paraphrase of f04 |
| p03 | How many weeks of paid leave does a primary caregiver receive after a birth? | 20 weeks | leave-policy | paraphrase of f06 |
| p04 | What is the maximum nightly hotel rate in a normal city? | 180 | travel-expense-policy | paraphrase of f11 |
| p05 | What's the reimbursement per mile for driving my own car on business? | 0.62 | travel-expense-policy | paraphrase of f14 |
| p06 | How long do I have to file my expense report after a trip? | 30 days | travel-expense-policy | paraphrase of f16 |
| p07 | What's the minimum number of characters a password must have? | 14 | access-security-standard | paraphrase of f18 |
| p08 | When does a just-in-time production access grant expire? | 4 hours | access-security-standard | paraphrase of f20 |
| p09 | How quickly must on-call acknowledge a SEV1 page? | 5 minutes | incident-response-runbook | paraphrase of f23 |
| p10 | Within how many hours must customers be told about a data breach? | 72 | incident-response-runbook | paraphrase of f26 |
| p11 | How long do we keep application logs? | 30 days | data-retention-policy | paraphrase of f28 |
| p12 | Where is EU customer data hosted? | Frankfurt | data-retention-policy | paraphrase of f31 |
| p13 | Which command starts the local dev environment? | qm dev up | engineering-onboarding | paraphrase of f33 |
| p14 | What uptime does Quillmere promise Enterprise customers each month? | 99.95 | support-sla | paraphrase of f37 |
| p15 | What's the heaviest load one person may lift by hand in the warehouse? | 23 kg | warehouse-safety | paraphrase of f40 |
| p16 | At what time does code freeze happen before the weekly release? | Monday, 12:00 | release-process | paraphrase of f41 |
| p17 | How much is the one-time payment for setting up a home office? | 600 | remote-work-policy | paraphrase of f46 |
| p18 | Which hours of the day are core collaboration time? | 10:00, 15:00 | remote-work-policy | paraphrase of f47 |
| p19 | How many requests per minute can an OAuth client make to Atlas v3? | 1,200 | atlas-api-v3 | paraphrase of n02 |
| p20 | How much does Starter cost per user per month on the 2024 price list? | 24 | pricing-2024 | paraphrase of n10 |
| p21 | What was Quillmere's total revenue for fiscal 2024? | 61.7 | annual-report-fy2024 | paraphrase of n18 |
| p22 | What is the maximum number of vacation days I can roll over to next year? | 5 | leave-policy | paraphrase of f02 |
| p23 | What's the daily meal allowance for trips abroad? | 85 | travel-expense-policy | paraphrase of f13 |
| p24 | Above what purchase amount are three quotes needed? | 10,000 | procurement-policy | paraphrase of f44 |
| p25 | For how many days are daily database backups retained? | 35 | data-retention-policy | paraphrase of f30 |
| p26 | How many days off do I get when an immediate family member dies? | 5 | leave-policy | paraphrase of f09 |

## multi_document (12)

| ID | Question | Expected keywords | Documents | Notes |
| --- | --- | --- | --- | --- |
| m01 | How much higher is the Atlas API v3 rate limit than the v2 rate limit? | 600, 1,200 | atlas-api-v2, atlas-api-v3 |  |
| m02 | By how much did the monthly Starter price change between 2023 and 2024? | 19, 24 | pricing-2023, pricing-2024 |  |
| m03 | How did revenue change from fiscal year 2023 to fiscal year 2024? | 48.2, 61.7 | annual-report-fy2023, annual-report-fy2024 |  |
| m04 | Why did revenue fall in the third quarter of 2024, and how was the price increase involved? | churn, Starter | annual-report-fy2024, pricing-2024 |  |
| m05 | What second factor must engineers with production access use, and after how many days can a new engineer get production access? | hardware security key, 30 | access-security-standard, engineering-onboarding |  |
| m06 | After a data breach, how quickly must customers be notified, and how long are security audit logs kept for the investigation? | 72, 400 | incident-response-runbook, data-retention-policy |  |
| m07 | Compare the free trial length in 2023 with the free trial length in 2024. | 14, 30 | pricing-2023, pricing-2024 |  |
| m08 | How many more employees did Quillmere have at the end of 2024 than at the end of 2023? | 412, 486 | annual-report-fy2023, annual-report-fy2024 |  |
| m09 | What approval does a 2,500 USD business trip need, and what approval does a 2,500 USD purchase need? | director | travel-expense-policy, procurement-policy |  |
| m10 | How much storage per user did the Team plan include in 2023 versus 2024? | 100 GB, 250 GB | pricing-2023, pricing-2024 |  |
| m11 | How long are support tickets retained, and how fast does a Team customer get a first response? | 3 years, 8 business hours | data-retention-policy, support-sla |  |
| m12 | How does webhook signing differ between Atlas API v2 and v3? | not signed, HMAC-SHA256 | atlas-api-v2, atlas-api-v3 |  |

## unanswerable (15)

| ID | Question | Expected keywords | Documents | Notes |
| --- | --- | --- | --- | --- |
| u01 | Which company provides Quillmere's dental insurance? | — | — | unanswerable |
| u02 | How many days of paid leave do contractors get? | — | — | unanswerable |
| u03 | What was Quillmere's revenue in fiscal year 2025? | — | — | unanswerable |
| u04 | What is the rate limit for Atlas API v4? | — | — | unanswerable |
| u05 | How much does Quillmere reimburse for airport parking? | — | — | unanswerable |
| u06 | Who is Quillmere's chief executive officer? | — | — | unanswerable |
| u07 | What was the price of the Starter plan in 2022? | — | — | unanswerable |
| u08 | How many forklifts does the warehouse own? | — | — | unanswerable |
| u09 | What is the maximum payload for Atlas API v1? | — | — | unanswerable |
| u10 | On which stock exchange is Quillmere listed? | — | — | unanswerable |
| u11 | How much does Quillmere reimburse for gym memberships? | — | — | unanswerable |
| u12 | Which programming language is the Atlas API written in? | — | — | unanswerable |
| u13 | How many paying customers did Quillmere have at the end of 2022? | — | — | unanswerable |
| u14 | What is the street address of the Lisbon office? | — | — | unanswerable |
| u15 | How long are video call recordings retained? | — | — | unanswerable |

## follow_up (10)

| ID | Question | Expected keywords | Documents | Notes |
| --- | --- | --- | --- | --- |
| c01 | And what about version 2? | 600 | atlas-api-v2 | after: What is the rate limit for Atlas API v3? |
| c02 | What about the secondary caregiver? | 6 weeks | leave-policy | after: How long is the primary caregiver's parental leave? |
| c03 | And in the following year? | 61.7 | annual-report-fy2024 | after: What was Quillmere's revenue in fiscal year 2023? |
| c04 | And weekly backups? | 1 year | data-retention-policy | after: How long are daily backups kept? |
| c05 | How much storage does that plan include? | 20 GB | pricing-2024 | after: What is the monthly Starter price in 2024? |
| c06 | And a SEV2 page? | 15 minutes | incident-response-runbook | after: How fast must a SEV1 page be acknowledged? |
| c07 | Which cities count as high-cost? | London, Tokyo | travel-expense-policy | after: What is the hotel cap in standard cities? |
| c08 | What about documentation-only changes? | 1 | engineering-onboarding | after: How many approving reviews do service changes need? |
| c09 | How often must forklift certification be renewed? | 3 years | warehouse-safety | after: What is the indoor forklift speed limit? |
| c10 | Which status code do v2 requests return after that date? | 410 | atlas-api-v2 | after: What is the Atlas API v2 sunset date? |
