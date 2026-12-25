# Routing evaluation (2026-12-25) — before one dev-set fix (superseded)

Kept for transparency. After this run the simple-question pattern was widened to accept "who/which <verb>" questions, based on dev queries d04 and d08 only.

- Dataset: `routing-queries-v1`, labels written before the new scoring was built.
- Every query is routed with the same strong retrieval context (confidence 0.8).
- Premium threshold: 4 points.

| Split | Queries | Previous router | Scored router |
| --- | --- | --- | --- |
| dev | 30 | 43.3% | 90.0% |
| holdout | 16 | 50.0% | 81.2% |
| all | 46 | 45.7% | 87.0% |

## Confusion, dev: previous router

| Label \ Routed | economy | standard | premium |
| --- | --- | --- | --- |
| economy | 3 | 3 | 3 |
| standard | 3 | 7 | 0 |
| premium | 0 | 8 | 3 |

## Confusion, dev: scored router

| Label \ Routed | economy | standard | premium |
| --- | --- | --- | --- |
| economy | 7 | 2 | 0 |
| standard | 1 | 9 | 0 |
| premium | 0 | 0 | 11 |

## Confusion, holdout: previous router

| Label \ Routed | economy | standard | premium |
| --- | --- | --- | --- |
| economy | 2 | 2 | 1 |
| standard | 1 | 4 | 0 |
| premium | 0 | 4 | 2 |

## Confusion, holdout: scored router

| Label \ Routed | economy | standard | premium |
| --- | --- | --- | --- |
| economy | 3 | 2 | 0 |
| standard | 1 | 4 | 0 |
| premium | 0 | 0 | 6 |

## Every query

| ID | Label | Previous | Scored | Signals | Query |
| --- | --- | --- | --- | --- | --- |
| d01 | economy | premium | economy | - | What is the design budget? |
| d02 | economy | premium | economy | - | What does the reason code column mean? |
| d03 | premium | standard | premium | causal_why(+2), asks_for_recommendation(+2), multiple_questions(+2) | Why did revenue fall in Q3 and what should we change? |
| d04 | economy | standard | standard | - | Who approves travel expenses? |
| d05 | economy | economy | economy | - | When does the support team start work? |
| d06 | economy | economy | economy | - | Where is the head office? |
| d07 | economy | standard | economy | - | How many vacation days do new employees get? |
| d08 | economy | standard | standard | - | Which database does the billing service use? |
| d09 | economy | economy | economy | - | Define retrieval-augmented generation. |
| d10 | economy | premium | economy | - | What is the multiple-choice section of the exam worth? |
| d11 | standard | standard | standard | explanation_instruction(+1) | Explain how cache invalidation works. |
| d12 | standard | standard | standard | explanation_instruction(+1) | Summarise the security policy. |
| d13 | standard | standard | standard | mechanism_question(+1) | How do I reset my password? |
| d14 | standard | standard | standard | explanation_instruction(+1), procedure(+1) | Describe the onboarding process for new engineers. |
| d15 | standard | economy | standard | procedure(+1) | What are the steps to request a new laptop? |
| d16 | standard | standard | standard | mechanism_question(+1) | How does the semantic cache decide whether a stored answer can be reused? |
| d17 | standard | economy | standard | explanation_instruction(+1) | List the responsibilities of the incident commander during an outage. |
| d18 | standard | economy | economy | - | What does the data retention policy say about customer emails? |
| d19 | standard | standard | standard | explanation_instruction(+1), procedure(+1) | Give an overview of the quarterly planning process. |
| d20 | standard | standard | standard | - | What happens when a payment fails? |
| d21 | premium | premium | premium | reasoning_instruction(+4) | Compare the Pro and Enterprise plans for a team of 50 people. |
| d22 | premium | standard | premium | comparison(+4) | What are the trade-offs between hosting in the EU region versus the US region? |
| d23 | premium | premium | premium | reasoning_instruction(+4) | Evaluate whether we should migrate the billing service to Postgres. |
| d24 | premium | standard | premium | causal_why(+2), asks_for_recommendation(+2), multiple_questions(+2) | Why are support tickets taking longer to resolve, and how could we reduce the backlog? |
| d25 | premium | standard | premium | comparison(+4) | What is the difference between the refund policy for annual plans and the one for monthly plans? |
| d26 | premium | standard | premium | reasoning_instruction(+4) | Recommend a rollout plan for the new authentication system that minimises downtime. |
| d27 | premium | standard | premium | comparison(+4), multiple_questions(+2), multiple_items(+2) | Which of the three vendor proposals offers the best value, and what are the risks of each? |
| d28 | premium | standard | premium | asks_for_recommendation(+2), constraints(+2) | How should we prioritise the security findings from the last audit given our limited engineering time? |
| d29 | premium | premium | premium | reasoning_instruction(+4), longer_query(+1) | Analyse the causes of the outage on 3 March and propose changes to prevent it from happening again. |
| d30 | premium | standard | premium | asks_for_recommendation(+2), multiple_questions(+2) | Is the current on-call rotation fair? What changes would make it more sustainable? |
| h01 | economy | standard | standard | procedure(+1) | Who owns the incident response process? |
| h02 | economy | economy | economy | - | What is the maximum upload size? |
| h03 | economy | economy | economy | - | When was the last security audit? |
| h04 | economy | premium | economy | - | What does the design review checklist contain? |
| h05 | economy | standard | standard | - | Which team maintains the reasoning engine? |
| h06 | standard | standard | standard | explanation_instruction(+1), procedure(+1) | Explain the escalation process for priority one incidents. |
| h07 | standard | standard | standard | mechanism_question(+1) | How do I configure single sign-on for my workspace? |
| h08 | standard | standard | standard | explanation_instruction(+1) | Summarise the main points of the remote work policy. |
| h09 | standard | economy | economy | - | What are the requirements for a strong password? |
| h10 | standard | standard | standard | explanation_instruction(+1) | Describe how documents are chunked before they are embedded. |
| h11 | premium | premium | premium | reasoning_instruction(+4), multiple_items(+2) | Contrast the two caching strategies and say which one suits read-heavy workloads. |
| h12 | premium | standard | premium | causal_why(+2), asks_for_recommendation(+2), multiple_questions(+2) | Why did customer churn rise last quarter, and what should the success team do about it? |
| h13 | premium | premium | premium | reasoning_instruction(+4), asks_for_recommendation(+2) | Should we build our own search index or keep using the managed service? Justify the answer. |
| h14 | premium | standard | premium | comparison(+4) | What are the pros and cons of moving the weekly release to a daily release? |
| h15 | premium | standard | premium | reasoning_instruction(+4), comparison(+4) | Assess the impact of the new pricing on small customers versus large customers. |
| h16 | premium | standard | premium | comparison(+4), multiple_questions(+2), mechanism_question(+1), longer_query(+1) | How do the hiring plans of the sales, support and engineering teams differ, and which is most at risk? |
