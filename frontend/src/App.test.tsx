import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import { authApi, ragApi } from './api'
import type { AuthUser } from './api'

const mocks = vi.hoisted(() => ({
  auth: {
    me: vi.fn(),
    login: vi.fn(),
    register: vi.fn(),
    logout: vi.fn(),
    changePassword: vi.fn(),
    listUsers: vi.fn(),
    createUser: vi.fn(),
    updateUserRole: vi.fn(),
    deactivateUser: vi.fn(),
    getDocumentPermissions: vi.fn(),
    setDocumentPermissions: vi.fn(),
  },
  rag: {
    listDocuments: vi.fn(),
    uploadDocument: vi.fn(),
    deleteDocument: vi.fn(),
    ask: vi.fn(),
    createIngestionJob: vi.fn(),
    getIngestionJob: vi.fn(),
    retryIngestionJob: vi.fn(),
    getMetrics: vi.fn(),
    getSettings: vi.fn(),
    getCacheStats: vi.fn(),
    getReadiness: vi.fn(),
    getEvaluationHealth: vi.fn(),
    getEvaluationDatasets: vi.fn(),
    getEvaluationRuns: vi.fn(),
    getEvaluationRun: vi.fn(),
    getEvaluationMetrics: vi.fn(),
    runEvaluation: vi.fn(),
  },
}))

vi.mock('./api', () => ({
  authApi: mocks.auth,
  ragApi: mocks.rag,
  getApiErrorMessage: (error: unknown) =>
    error instanceof Error ? error.message : 'Request failed',
}))

const viewer: AuthUser = {
  id: 'user-viewer',
  email: 'viewer@example.com',
  display_name: 'Viewer Account',
  tenant_id: 'tenant-viewer',
  role: 'VIEWER',
  is_active: true,
}

function renderApp() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <App />
    </QueryClientProvider>,
  )
}

describe('authentication UI', () => {
  beforeEach(() => {
    window.localStorage.clear()
    vi.stubGlobal(
      'matchMedia',
      vi.fn().mockReturnValue({
        matches: false,
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
      }),
    )
    vi.mocked(ragApi.listDocuments).mockResolvedValue({
      documents: [],
      total_count: 0,
      corpus_dir: '/tenant/documents',
    })
    vi.mocked(ragApi.getMetrics).mockResolvedValue({
      total_requests: 0,
      cache_hit_count: 0,
      cache_miss_count: 0,
      cache_hit_rate: 0,
      avg_latency_ms: 0,
      p50_latency_ms: 0,
      p95_latency_ms: 0,
      total_cost_usd: 0,
      cheap_route_count: 0,
      strong_route_count: 0,
      escalated_count: 0,
      total_input_tokens: 0,
      total_output_tokens: 0,
      indexed_documents: 0,
      indexed_chunks: 0,
    })
    vi.mocked(ragApi.getCacheStats).mockResolvedValue({
      enabled: true,
      threshold: 0.9,
      ttl_seconds: 120,
      total_entries: 0,
      hits: 0,
      misses: 0,
      corpus_version: 'version-1',
    })
    vi.mocked(ragApi.getReadiness).mockResolvedValue({ status: 'ready' })
  })

  afterEach(() => {
    cleanup()
    vi.unstubAllGlobals()
  })

  it('shows sign-in instead of workspace content without a valid session', async () => {
    vi.mocked(authApi.me).mockRejectedValue({ response: { status: 401 } })

    renderApp()

    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeTruthy()
    expect(screen.queryByRole('navigation', { name: 'Main navigation' })).toBeNull()
  })

  it('logs in and hides admin navigation for a viewer', async () => {
    vi.mocked(authApi.me).mockRejectedValueOnce({ response: { status: 401 } })
    vi.mocked(authApi.login).mockResolvedValue(viewer)

    renderApp()
    fireEvent.change(await screen.findByLabelText('Email'), {
      target: { value: viewer.email },
    })
    fireEvent.change(screen.getByLabelText(/Password/), {
      target: { value: 'viewer-account-long-password' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Sign in' }))

    expect(await screen.findByRole('button', { name: 'Overview' })).toBeTruthy()
    expect(screen.getByText('VIEWER')).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Team & access' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'System & settings' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Evaluation' })).toBeNull()
  })

  it('uploads a document and displays the completed ingestion job', async () => {
    const editor: AuthUser = { ...viewer, role: 'EDITOR' }
    vi.mocked(authApi.me).mockResolvedValue(editor)
    vi.mocked(ragApi.uploadDocument).mockResolvedValue({
      filename: 'notes.docx',
      size_bytes: 64,
      message: 'uploaded',
    })
    vi.mocked(ragApi.createIngestionJob).mockResolvedValue({
      id: 'job-1',
      status: 'completed',
      progress: 100,
      attempt_count: 1,
      max_attempts: 3,
      next_attempt_at: null,
      documents_ingested: 1,
      chunks_indexed: 12,
      corpus_version: 'version-1',
      error_code: null,
      created_at: '2025-01-01T00:00:00Z',
      updated_at: '2025-01-01T00:00:01Z',
      completed_at: '2025-01-01T00:00:01Z',
    })

    renderApp()
    fireEvent.click(await screen.findByRole('button', { name: 'Documents' }))
    const file = new File(['Word document contents'], 'notes.docx', {
      type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    })
    fireEvent.change(screen.getByLabelText('Choose a TXT, PDF, or DOCX file'), {
      target: { files: [file] },
    })

    expect(await screen.findByText(/Ingestion completed/)).toBeTruthy()
    expect(screen.getByText(/1 documents, 12 chunks/)).toBeTruthy()
    expect(ragApi.createIngestionJob).toHaveBeenCalledOnce()
  })

  it('re-indexes the remaining corpus after deleting a document', async () => {
    vi.stubGlobal('confirm', vi.fn().mockReturnValue(true))
    vi.mocked(authApi.me).mockResolvedValue({ ...viewer, role: 'EDITOR' })
    vi.mocked(ragApi.listDocuments).mockResolvedValue({
      documents: ['a.docx', 'b.txt'].map((name) => ({
        name,
        path: name,
        size_bytes: 10,
        extension: name.slice(-4),
        modified_at: 'now',
        can_edit: true,
      })),
      total_count: 2,
      corpus_dir: '/tenant/documents',
    })
    vi.mocked(ragApi.deleteDocument).mockResolvedValue({
      filename: 'a.docx',
      message: 'a.docx deleted',
      reindex_required: true,
    })
    vi.mocked(ragApi.createIngestionJob).mockClear()
    vi.mocked(ragApi.createIngestionJob).mockResolvedValue({
      id: 'job-2',
      status: 'completed',
      progress: 100,
      attempt_count: 1,
      max_attempts: 3,
      next_attempt_at: null,
      documents_ingested: 1,
      chunks_indexed: 4,
      corpus_version: 'version-2',
      error_code: null,
      created_at: '2025-01-01T00:00:00Z',
      updated_at: '2025-01-01T00:00:01Z',
      completed_at: '2025-01-01T00:00:01Z',
    })

    renderApp()
    fireEvent.click(await screen.findByRole('button', { name: /Documents/ }))
    fireEvent.click(await screen.findByRole('button', { name: 'Delete a.docx' }))

    expect(await screen.findByText('Indexed 1 documents and 4 chunks.')).toBeTruthy()
    expect(screen.getByText('a.docx deleted')).toBeTruthy()
    expect(ragApi.createIngestionJob).toHaveBeenCalledOnce()
  })

  it('keeps conversation context within the API length limit', async () => {
    vi.mocked(authApi.me).mockResolvedValue(viewer)
    vi.mocked(ragApi.ask).mockResolvedValue({
      status: 'supported',
      answer: 'a'.repeat(2000),
      citations: [],
      provider: 'local-extractive',
      cache_hit: false,
      route: 'cheap',
      escalated: false,
      cost_usd: null,
      input_tokens: null,
      output_tokens: null,
    })

    renderApp()
    fireEvent.click(await screen.findByRole('button', { name: 'Ask your corpus' }))
    for (let turn = 1; turn <= 5; turn += 1) {
      fireEvent.change(screen.getByLabelText('Message your knowledge base'), {
        target: { value: `${turn} ${'question '.repeat(100)}` },
      })
      fireEvent.click(screen.getByRole('button', { name: 'Send' }))
      await waitFor(() => expect(ragApi.ask).toHaveBeenCalledTimes(turn))
      await screen.findByRole('button', { name: 'Send' })
    }

    const context = vi.mocked(ragApi.ask).mock.calls[4]?.[1] ?? []
    expect(context).toHaveLength(8)
    expect(context.reduce((total, turn) => total + turn.content.length, 0)).toBeLessThanOrEqual(3600)
  })

  it('lets an admin run a dataset evaluation and view returned results', async () => {
    const admin: AuthUser = { ...viewer, role: 'ADMIN' }
    const detail = {
      run_id: 'run-1',
      dataset_id: 'synthetic-rag-v1',
      dataset_version: '1',
      status: 'completed',
      created_at: '2025-01-01T00:00:00Z',
      success_count: 20,
      failure_count: 0,
      retrieval: { '5': { recall: 0.75, mrr: 0.5 } },
      answer_quality: { heuristic_keyword_coverage: 0.8 },
      latency: { total_ms: { count: 20, mean_ms: 12, p95_ms: 20 } },
      cost: { estimated_total_usd: null, actual_cost_usd: null, status: 'unknown' },
      stage_availability: { reranking_ms: 'disabled', model_routing_ms: 'not_used' },
    }
    vi.mocked(authApi.me).mockResolvedValue(admin)
    vi.mocked(authApi.listUsers).mockResolvedValue([])
    vi.mocked(ragApi.getSettings).mockResolvedValue({
      app_name: 'Test RAG',
      app_env: 'testing',
      log_level: 'INFO',
      corpus_dir: '/tmp/documents',
      corpus_version: 'v1',
      embedding_model: 'hash',
      embedding_dimension: 96,
      qdrant_local_path: '/tmp/qdrant',
      qdrant_collection: 'documents',
      semantic_cache_enabled: true,
      cache_threshold: 0.9,
      cache_ttl_seconds: 86400,
      llm_provider: 'mock',
      cheap_model: 'cheap',
      strong_model: 'strong',
      escalation_enabled: false,
      cheap_input_price: null,
      cheap_output_price: null,
      strong_input_price: null,
      strong_output_price: null,
      tenant_auth_enabled: true,
    })
    vi.mocked(ragApi.getEvaluationHealth).mockResolvedValue({
      status: 'ready',
      dataset_count: 1,
      provider_calls_enabled: false,
      maximum_cases_per_run: 50,
    })
    vi.mocked(ragApi.getEvaluationDatasets).mockResolvedValue([
      {
        dataset_id: 'synthetic-rag-v1',
        version: '1',
        name: 'Synthetic benchmark',
        synthetic: true,
        case_count: 20,
        document_count: 4,
      },
    ])
    vi.mocked(ragApi.getEvaluationRuns).mockResolvedValue([])
    vi.mocked(ragApi.getEvaluationMetrics).mockResolvedValue({
      run_count: 0,
      completed_count: 0,
      failed_count: 0,
      dataset_count: 0,
      datasets: [],
      successful_cases: 0,
      failed_cases: 0,
    })
    vi.mocked(ragApi.runEvaluation).mockResolvedValue(detail)
    vi.mocked(ragApi.getEvaluationRun).mockResolvedValue(detail)

    renderApp()
    fireEvent.click(await screen.findByRole('button', { name: 'Evaluation' }))
    expect(await screen.findByRole('heading', { name: 'RAG evaluation' })).toBeTruthy()
    fireEvent.click(await screen.findByRole('checkbox', {
      name: 'Compare baseline and retrieval intelligence',
    }))
    fireEvent.click(await screen.findByRole('button', { name: 'Run evaluation' }))

    expect(await screen.findByText('synthetic-rag-v1 · completed')).toBeTruthy()
    expect(vi.mocked(ragApi.runEvaluation).mock.calls[0]?.[0]).toEqual({
      dataset_id: 'synthetic-rag-v1',
      k_values: [1, 3, 5],
      compare_cache: true,
      compare_retrieval: true,
    })
    const recallMetric = await screen.findByText('Recall@5')
    expect(recallMetric.parentElement?.textContent).toContain('0.750')
  })

  it('creates an account and tenant from the registration form', async () => {
    const admin: AuthUser = { ...viewer, role: 'ADMIN' }
    vi.mocked(authApi.me).mockRejectedValueOnce({ response: { status: 401 } })
    vi.mocked(authApi.register).mockResolvedValue(admin)

    renderApp()
    fireEvent.click(await screen.findByRole('button', { name: 'Create an account' }))
    fireEvent.change(screen.getByLabelText('Your name'), {
      target: { value: admin.display_name },
    })
    fireEvent.change(screen.getByLabelText('Workspace name'), {
      target: { value: 'Private workspace' },
    })
    fireEvent.change(screen.getByLabelText('Email'), {
      target: { value: admin.email },
    })
    fireEvent.change(screen.getByLabelText(/Password/), {
      target: { value: 'administrator-account-long-password' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Create private workspace' }))

    expect(await screen.findByText('ADMIN')).toBeTruthy()
    expect(authApi.register).toHaveBeenCalledWith({
      email: admin.email,
      display_name: admin.display_name,
      tenant_name: 'Private workspace',
      password: 'administrator-account-long-password',
    })
  })

  it('shows the authentication error when login fails', async () => {
    vi.mocked(authApi.me).mockRejectedValueOnce({ response: { status: 401 } })
    vi.mocked(authApi.login).mockRejectedValue(new Error('Invalid email or password.'))

    renderApp()
    fireEvent.change(await screen.findByLabelText('Email'), {
      target: { value: viewer.email },
    })
    fireEvent.change(screen.getByLabelText('Password'), {
      target: { value: 'incorrect-password' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Sign in' }))

    expect((await screen.findByRole('alert')).textContent).toContain(
      'Invalid email or password.',
    )
    await waitFor(() => expect(authApi.login).toHaveBeenCalledOnce())
  })

  it('returns to sign-in after signing out', async () => {
    vi.mocked(authApi.me).mockResolvedValue(viewer)
    vi.mocked(authApi.logout).mockResolvedValue(undefined)

    renderApp()
    fireEvent.click(await screen.findByRole('button', { name: 'Sign out' }))

    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeTruthy()
  })

  it('returns to sign-in when the session-expired event is received', async () => {
    vi.mocked(authApi.me).mockResolvedValue(viewer)

    renderApp()
    expect(await screen.findByRole('button', { name: 'Overview' })).toBeTruthy()
    window.dispatchEvent(new Event('rag-session-expired'))

    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeTruthy()
  })
})
