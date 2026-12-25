# API reference

## Health and Authentication

| Method | Endpoint | Description |
|---|---|---|
| GET | `/health` | Liveness check |
| GET | `/ready` | Readiness and configuration check |
| POST | `/auth/register` | Register tenant and first ADMIN |
| POST | `/auth/login` | User login |
| POST | `/auth/refresh` | Rotate refresh session |
| POST | `/auth/logout` | Revoke current session |
| GET | `/auth/me` | Retrieve current profile and role |
| POST | `/auth/change-password` | Change password and revoke sessions |
| GET / POST | `/auth/users` | ADMIN: List or add tenant users |
| PATCH | `/auth/users/{user_id}/role` | ADMIN: Update user role |
| DELETE | `/auth/users/{user_id}` | ADMIN: Deactivate user |

## Document Management

| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/v1/documents` | List readable documents |
| POST | `/api/v1/documents/upload` | Upload document (ADMIN/EDITOR) |
| DELETE | `/api/v1/documents/{filename}` | Delete authorized document |
| GET / PUT | `/api/v1/documents/{filename}/permissions` | ADMIN: Manage document permissions |

## Ingestion

| Method | Endpoint | Description |
|---|---|---|
| POST | `/api/v1/ingest` | Synchronous indexing compatibility endpoint |
| POST | `/api/v1/ingestion-jobs` | Queue background indexing |
| GET | `/api/v1/ingestion-jobs` | List tenant ingestion jobs |
| GET | `/api/v1/ingestion-jobs/{job_id}` | Retrieve job status and progress |
| POST | `/api/v1/ingestion-jobs/{job_id}/retry` | Retry failed ingestion job |

## Question Answering and Cache

| Method | Endpoint | Description |
|---|---|---|
| POST | `/api/v1/ask` | Ask questions against permitted documents |
| GET | `/api/v1/metrics` | Retrieve tenant usage metrics |
| GET | `/api/v1/cache/stats` | Retrieve cache statistics |
| POST | `/api/v1/cache/invalidate` | Clear tenant cache |

## Settings and Routing

| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/v1/settings` | ADMIN: Application settings |
| GET | `/api/v1/routing/status` | ADMIN: Provider and tier readiness |

## Evaluation

| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/v1/evaluation/health` | Evaluator readiness |
| GET | `/api/v1/evaluation/datasets` | List available datasets |
| POST | `/api/v1/evaluation/run` | Execute evaluation |
| GET | `/api/v1/evaluation/results` | Retrieve evaluation history |
| GET | `/api/v1/evaluation/results/{run_id}` | Retrieve a specific evaluation |
| GET | `/api/v1/evaluation/metrics` | Aggregate evaluation metrics |
| GET | `/api/v1/evaluation/compare` | Compare two evaluation runs |

Unsafe cookie-authenticated requests require a CSRF token in `X-CSRF-Token`. The frontend client manages this automatically.

## Roles and permissions

The application implements three tenant roles.

| Capability | ADMIN | EDITOR | VIEWER |
|---|:---:|:---:|:---:|
| Manage users and roles | Yes | No | No |
| Manage document grants | Yes | No | No |
| Read all tenant documents | Yes | No | No |
| Read owned/granted documents | Yes | Yes | Yes |
| Upload documents | Yes | Yes | No |
| Edit/delete authorized documents | Yes | Yes | No |
| Query permitted documents | Yes | Yes | Yes |
| Run evaluations | Yes | No | No |
| View evaluation history | Yes | No | No |
| View tenant settings | Yes | No | No |

Document permissions are tenant-scoped.

Retrieval and semantic-cache operations are constrained by the user's allowed document scope.
