import axios from 'axios'

export interface DocumentInfo {
  name: string
  path: string
  size_bytes: number
  extension: string
  modified_at: string
  can_edit?: boolean
  version?: number
}

export interface AuthUser {
  id: string
  email: string
  display_name: string
  tenant_id: string
  role: 'ADMIN' | 'EDITOR' | 'VIEWER'
  is_active?: boolean
}

export interface RegisterInput {
  email: string
  display_name: string
  tenant_name: string
  password: string
}

export interface UserCreateInput {
  email: string
  display_name: string
  password: string
  role: AuthUser['role']
}

export interface DocumentPermission {
  user_id: string
  can_read: boolean
  can_edit: boolean
}

export interface DocumentListResponse {
  documents: DocumentInfo[]
  total_count: number
  corpus_dir: string
}

export interface DocumentUploadResponse {
  filename: string
  size_bytes: number
  message: string
}

export interface DocumentDeleteResponse {
  filename: string
  message: string
  reindex_required?: boolean
}

export interface IngestResponse {
  documents_ingested: number
  chunks_indexed: number
  corpus_version: string
}

export interface IngestionJob {
  id: string
  status: 'pending' | 'processing' | 'completed' | 'failed'
  progress: number
  attempt_count: number
  max_attempts: number
  next_attempt_at: string | null
  documents_ingested: number | null
  chunks_indexed: number | null
  corpus_version: string | null
  error_code: string | null
  created_at: string
  updated_at: string
  completed_at: string | null
}

export interface Citation {
  document_id: string
  chunk_id: string
  source_path: string
  retrieval_score: number
}

export interface ConversationTurn {
  role: 'user' | 'assistant'
  content: string
}

export interface AskResponse {
  status: 'supported' | 'insufficient_evidence'
  answer: string
  citations: Citation[]
  provider: string
  model?: string | null
  cache_hit: boolean
  cache_status?: 'exact_hit' | 'semantic_hit' | 'miss' | 'invalidated' | 'bypassed'
  cache_reason?: string
  cache_similarity?: number | null
  route: 'cheap' | 'strong'
  escalated: boolean
  selected_provider?: string | null
  selected_model?: string | null
  selected_tier?: 'economy' | 'standard' | 'premium' | 'not_required' | null
  routing_reason?: string | null
  fallback_applied?: boolean
  response_latency_ms?: number | null
  generation_latency_ms?: number | null
  estimated_cost_usd?: number | null
  cost_status?: 'estimated' | 'actual' | 'unknown' | 'not_required'
  total_tokens?: number | null
  token_usage_status?: 'actual' | 'unknown' | 'not_required'
  cost_usd: number | null
  input_tokens: number | null
  output_tokens: number | null
}

export interface MetricsSummary {
  total_requests: number
  cache_hit_count: number
  cache_miss_count: number
  cache_hit_rate: number
  avg_latency_ms: number
  p50_latency_ms: number
  p95_latency_ms: number
  total_cost_usd: number | null
  estimated_cost_usd?: number | null
  actual_cost_usd?: number | null
  cost_unknown_requests?: number
  token_usage_unknown_requests?: number
  model_usage?: Array<{ provider: string; model: string; count: number }>
  cheap_route_count: number
  strong_route_count: number
  escalated_count: number
  total_input_tokens: number
  total_output_tokens: number
  indexed_documents: number
  indexed_chunks: number
}

export interface SystemSettings {
  app_name: string
  app_env: string
  log_level: string
  corpus_dir: string
  corpus_version: string
  embedding_model: string
  embedding_dimension: number
  qdrant_local_path: string
  qdrant_collection: string
  semantic_cache_enabled: boolean
  cache_threshold: number
  cache_ttl_seconds: number
  llm_provider: string
  cheap_model: string
  strong_model: string
  escalation_enabled: boolean
  routing_enabled?: boolean
  maximum_model_tier?: 'economy' | 'standard' | 'premium'
  cheap_input_price: number | null
  cheap_output_price: number | null
  strong_input_price: number | null
  strong_output_price: number | null
  tenant_auth_enabled: boolean
}

export interface CacheStats {
  enabled: boolean
  threshold: number
  ttl_seconds: number
  total_entries: number
  hits: number
  misses: number
  corpus_version: string
}

export interface RoutingTierStatus {
  provider: string
  model: string
  enabled: boolean
  available: boolean
}

export interface RoutingStatus {
  enabled: boolean
  maximum_tier: 'economy' | 'standard' | 'premium'
  tiers: Partial<Record<'economy' | 'standard' | 'premium', RoutingTierStatus>>
  fallback_configured: boolean
}

export interface EvaluationDataset {
  dataset_id: string
  version: string
  name: string
  synthetic: boolean
  case_count: number
  document_count: number
}

export interface EvaluationHealth {
  status: 'ready' | 'unavailable'
  dataset_count: number
  provider_calls_enabled: boolean
  maximum_cases_per_run: number
}

export interface EvaluationRunSummary {
  run_id: string
  dataset_id: string
  dataset_version: string
  status: string
  created_at: string
  completed_at?: string | null
  error_code?: string | null
  case_count?: number | null
  retrieval?: Record<string, Record<string, number | null>>
  answer_quality?: Record<string, number | null>
  latency?: Record<string, { count: number; mean_ms: number | null; p95_ms: number | null }>
  cost?: { estimated_total_usd: number | null; actual_cost_usd: number | null; status: string }
}

export interface EvaluationRunDetail extends EvaluationRunSummary {
  run_id: string
  success_count: number
  failure_count: number
  dataset_synthetic?: boolean
  configuration?: Record<string, unknown>
  stage_availability?: Record<string, string>
  evaluation_cases_per_second?: number | null
  cache?: {
    decisions?: Record<string, number>
    generation_calls_avoided?: number
    embedding_calls_avoided?: number
    estimated_savings_usd?: number | null
    mean_latency_delta_ms?: number | null
  }
  routing?: {
    tiers?: Record<string, Record<string, unknown>>
    provider_calls_enabled?: boolean
    budget_blocked_count?: number
  }
  case_results?: Array<Record<string, unknown>>
  retrieval_comparison?: {
    status?: string
    metrics?: Record<string, Record<string, Record<string, number | null>>>
    delta_intelligent_minus_baseline?: Record<string, Record<string, number | null>>
    latency?: Record<string, { mean_ms: number | null; p95_ms: number | null }>
    embedding_input_tokens?: Record<string, number>
    additional_embedding_input_tokens?: number
    estimated_embedding_cost_usd?: Record<string, number> | null
    embedding_cost_status?: string
  } | null
}

export interface EvaluationMetrics {
  run_count: number
  completed_count: number
  failed_count: number
  dataset_count: number
  datasets: string[]
  successful_cases: number
  failed_cases: number
}

export interface HealthResponse {
  status: 'ok' | 'ready'
}

// Local model generation and synchronous evaluation can far exceed the default timeout, and
// changes to a workspace's documents wait for its running answer to finish.
const LONG_REQUEST_TIMEOUT_MS = 10 * 60_000

const client = axios.create({
  timeout: 30_000,
  withCredentials: true,
})

function getCsrfToken(): string | null {
  const cookie = document.cookie
    .split('; ')
    .find((part) => part.startsWith('csrf_token=') || part.startsWith('__Host-csrf_token='))
  if (!cookie) return null
  const separator = cookie.indexOf('=')
  return decodeURIComponent(cookie.slice(separator + 1))
}

declare module 'axios' {
  interface InternalAxiosRequestConfig {
    authRetry?: boolean
  }
}

let refreshRequest: Promise<void> | null = null

client.interceptors.request.use((config) => {
  if (['post', 'put', 'patch', 'delete'].includes(config.method?.toLowerCase() ?? '')) {
    const csrfToken = getCsrfToken()
    if (csrfToken) config.headers.set('X-CSRF-Token', csrfToken)
  }
  return config
})

client.interceptors.response.use(
  (response) => response,
  async (error: unknown) => {
    if (!axios.isAxiosError(error)) return Promise.reject(error)
    const config = error.config
    const url = config?.url ?? ''
    const authEndpoint = [
      '/auth/login',
      '/auth/register',
      '/auth/refresh',
      '/auth/logout',
    ].some((endpoint) => url.startsWith(endpoint))
    if (
      error.response?.status !== 401 ||
      !config ||
      config.authRetry ||
      authEndpoint
    ) {
      return Promise.reject(error)
    }

    config.authRetry = true
    try {
      refreshRequest ??= client
        .post('/auth/refresh')
        .then(() => undefined)
        .finally(() => {
          refreshRequest = null
        })
      await refreshRequest
      return client(config)
    } catch {
      window.dispatchEvent(new Event('rag-session-expired'))
      return Promise.reject(error)
    }
  },
)

export const authApi = {
  async me(): Promise<AuthUser> {
    return (await client.get<AuthUser>('/auth/me')).data
  },
  async login(email: string, password: string): Promise<AuthUser> {
    const body = new URLSearchParams({ username: email, password })
    return (
      await client.post<AuthUser>('/auth/login', body, {
        headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      })
    ).data
  },
  async register(payload: RegisterInput): Promise<AuthUser> {
    return (await client.post<AuthUser>('/auth/register', payload)).data
  },
  async logout(): Promise<void> {
    await client.post('/auth/logout')
  },
  async changePassword(currentPassword: string, newPassword: string): Promise<void> {
    await client.post('/auth/change-password', {
      current_password: currentPassword,
      new_password: newPassword,
    })
  },
  async listUsers(): Promise<AuthUser[]> {
    return (await client.get<{ users: AuthUser[] }>('/auth/users')).data.users
  },
  async createUser(payload: UserCreateInput): Promise<AuthUser> {
    return (await client.post<AuthUser>('/auth/users', payload)).data
  },
  async updateUserRole(userId: string, role: AuthUser['role']): Promise<AuthUser> {
    return (await client.patch<AuthUser>(`/auth/users/${encodeURIComponent(userId)}/role`, { role })).data
  },
  async deactivateUser(userId: string): Promise<void> {
    await client.delete(`/auth/users/${encodeURIComponent(userId)}`)
  },
  async getDocumentPermissions(filename: string): Promise<DocumentPermission[]> {
    return (
      await client.get<{ permissions: DocumentPermission[] }>(
        `/api/v1/documents/${encodeURIComponent(filename)}/permissions`,
      )
    ).data.permissions
  },
  async setDocumentPermissions(
    filename: string,
    permissions: DocumentPermission[],
  ): Promise<void> {
    await client.put(`/api/v1/documents/${encodeURIComponent(filename)}/permissions`, {
      permissions,
    }, { timeout: LONG_REQUEST_TIMEOUT_MS })
  },
}

export const ragApi = {
  async getReadiness(): Promise<HealthResponse> {
    return (await client.get<HealthResponse>('/ready')).data
  },
  async listDocuments(): Promise<DocumentListResponse> {
    return (await client.get<DocumentListResponse>('/api/v1/documents')).data
  },
  async uploadDocument(
    file: File,
    onProgress?: (progress: number | null) => void,
  ): Promise<DocumentUploadResponse> {
    const body = new FormData()
    body.append('file', file)
    return (
      await client.post<DocumentUploadResponse>('/api/v1/documents/upload', body, {
        timeout: LONG_REQUEST_TIMEOUT_MS,
        onUploadProgress: (event) => {
          onProgress?.(event.total ? Math.round((event.loaded / event.total) * 100) : null)
        },
      })
    ).data
  },
  async deleteDocument(filename: string): Promise<DocumentDeleteResponse> {
    return (
      await client.delete<DocumentDeleteResponse>(
        `/api/v1/documents/${encodeURIComponent(filename)}`,
        { timeout: LONG_REQUEST_TIMEOUT_MS },
      )
    ).data
  },
  async ingestDocuments(): Promise<IngestResponse> {
    return (await client.post<IngestResponse>('/api/v1/ingest')).data
  },
  async createIngestionJob(): Promise<IngestionJob> {
    return (await client.post<IngestionJob>('/api/v1/ingestion-jobs')).data
  },
  async getIngestionJob(jobId: string): Promise<IngestionJob> {
    return (
      await client.get<IngestionJob>(
        `/api/v1/ingestion-jobs/${encodeURIComponent(jobId)}`,
      )
    ).data
  },
  async retryIngestionJob(jobId: string): Promise<IngestionJob> {
    return (
      await client.post<IngestionJob>(
        `/api/v1/ingestion-jobs/${encodeURIComponent(jobId)}/retry`,
      )
    ).data
  },
  async ask(
    query: string,
    conversationContext: ConversationTurn[] = [],
  ): Promise<AskResponse> {
    return (
      await client.post<AskResponse>('/api/v1/ask', {
        query,
        top_k: 5,
        conversation_context: conversationContext,
      }, { timeout: LONG_REQUEST_TIMEOUT_MS })
    ).data
  },
  async getMetrics(): Promise<MetricsSummary> {
    return (await client.get<MetricsSummary>('/api/v1/metrics')).data
  },
  async getSettings(): Promise<SystemSettings> {
    return (await client.get<SystemSettings>('/api/v1/settings')).data
  },
  async getCacheStats(): Promise<CacheStats> {
    return (await client.get<CacheStats>('/api/v1/cache/stats')).data
  },
  async getRoutingStatus(): Promise<RoutingStatus> {
    return (await client.get<RoutingStatus>('/api/v1/routing/status')).data
  },
  async getEvaluationHealth(): Promise<EvaluationHealth> {
    return (await client.get<EvaluationHealth>('/api/v1/evaluation/health')).data
  },
  async getEvaluationDatasets(): Promise<EvaluationDataset[]> {
    return (
      await client.get<{ datasets: EvaluationDataset[] }>('/api/v1/evaluation/datasets')
    ).data.datasets
  },
  async getEvaluationRuns(limit = 50): Promise<EvaluationRunSummary[]> {
    return (
      await client.get<{ runs: EvaluationRunSummary[] }>('/api/v1/evaluation/results', {
        params: { limit },
      })
    ).data.runs
  },
  async getEvaluationRun(runId: string): Promise<EvaluationRunDetail> {
    return (
      await client.get<EvaluationRunDetail>(
        `/api/v1/evaluation/results/${encodeURIComponent(runId)}`,
      )
    ).data
  },
  async getEvaluationMetrics(): Promise<EvaluationMetrics> {
    return (await client.get<EvaluationMetrics>('/api/v1/evaluation/metrics')).data
  },
  async runEvaluation(payload: {
    dataset_id: string
    k_values: number[]
    compare_cache: boolean
    compare_retrieval?: boolean
  }): Promise<EvaluationRunDetail> {
    return (
      await client.post<EvaluationRunDetail>('/api/v1/evaluation/run', payload, {
        timeout: LONG_REQUEST_TIMEOUT_MS,
      })
    ).data
  },
}

export function getApiErrorMessage(error: unknown): string {
  if (axios.isAxiosError<{ detail?: unknown }>(error)) {
    const detail = error.response?.data?.detail
    if (typeof detail === 'string' && detail.trim()) return detail
    if (error.response?.status) {
      return `The API returned an error (${error.response.status}). Please try again.`
    }
    return 'Could not reach the local API. Check that the backend is running on port 8000.'
  }

  return error instanceof Error ? error.message : 'An unexpected error occurred.'
}
