import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import { authApi, ragApi } from './api'
import type { AskResponse, AuthUser } from './api'

// Workflow tests for login, upload, ask and document-permission editing. The API module is
// mocked, so these check what the UI sends and shows, not the backend.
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

const base: AuthUser = {
  id: 'user-1',
  email: 'person@example.com',
  display_name: 'Test Person',
  tenant_id: 'tenant-1',
  role: 'VIEWER',
  is_active: true,
}
const admin: AuthUser = { ...base, id: 'admin-1', email: 'admin@example.com', role: 'ADMIN' }
const editor: AuthUser = { ...base, id: 'editor-1', email: 'editor@example.com', role: 'EDITOR' }
const viewer: AuthUser = { ...base, id: 'viewer-1', email: 'viewer@example.com', display_name: 'Vera Viewer' }

const completedJob = {
  id: 'job-1',
  status: 'completed',
  progress: 100,
  attempt_count: 1,
  max_attempts: 3,
  next_attempt_at: null,
  documents_ingested: 2,
  chunks_indexed: 7,
  corpus_version: 'version-2',
  error_code: null,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:01Z',
  completed_at: '2026-01-01T00:00:01Z',
} as const

function documentList(names: string[]) {
  return {
    documents: names.map((name) => ({
      name,
      path: name,
      size_bytes: 10,
      extension: name.slice(name.lastIndexOf('.')),
      modified_at: 'now',
      can_edit: true,
    })),
    total_count: names.length,
    corpus_dir: '/tenant/documents',
  }
}

function renderApp() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <App />
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  window.localStorage.clear()
  vi.stubGlobal(
    'matchMedia',
    vi.fn().mockReturnValue({ matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() }),
  )
  vi.mocked(ragApi.listDocuments).mockResolvedValue(documentList([]))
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

describe('login', () => {
  it('sends the typed credentials and opens the workspace for that user', async () => {
    vi.mocked(authApi.me).mockRejectedValueOnce({ response: { status: 401 } })
    vi.mocked(authApi.login).mockResolvedValue(viewer)

    renderApp()
    fireEvent.change(await screen.findByLabelText('Email'), { target: { value: viewer.email } })
    fireEvent.change(screen.getByLabelText(/Password/), { target: { value: 'a-long-enough-password' } })
    fireEvent.click(screen.getByRole('button', { name: 'Sign in' }))

    expect(await screen.findByRole('button', { name: 'Overview' })).toBeTruthy()
    expect(authApi.login).toHaveBeenCalledWith(viewer.email, 'a-long-enough-password')
    expect(screen.queryByRole('heading', { name: 'Sign in' })).toBeNull()
  })
})

describe('upload', () => {
  it('uploads the chosen file, then indexes the corpus and reports the counts', async () => {
    vi.mocked(authApi.me).mockResolvedValue(editor)
    vi.mocked(ragApi.uploadDocument).mockResolvedValue({
      filename: 'policy.txt',
      size_bytes: 42,
      message: 'uploaded',
    })
    vi.mocked(ragApi.createIngestionJob).mockResolvedValue(completedJob)

    renderApp()
    fireEvent.click(await screen.findByRole('button', { name: 'Documents' }))
    const file = new File(['The hotel limit is 180 USD.'], 'policy.txt', { type: 'text/plain' })
    fireEvent.change(screen.getByLabelText('Choose a TXT, PDF, or DOCX file'), {
      target: { files: [file] },
    })

    expect(await screen.findByText('policy.txt uploaded. Indexed 2 documents and 7 chunks.')).toBeTruthy()
    expect(vi.mocked(ragApi.uploadDocument).mock.calls[0]?.[0]).toBe(file)
    expect(ragApi.createIngestionJob).toHaveBeenCalledOnce()
  })

  it('rejects an unsupported file type without calling the API', async () => {
    vi.mocked(authApi.me).mockResolvedValue(editor)

    renderApp()
    fireEvent.click(await screen.findByRole('button', { name: 'Documents' }))
    const file = new File(['binary'], 'archive.zip', { type: 'application/zip' })
    fireEvent.change(screen.getByLabelText('Choose a TXT, PDF, or DOCX file'), {
      target: { files: [file] },
    })

    expect(await screen.findByText('Unsupported file format. Choose a PDF, DOCX, or TXT file.')).toBeTruthy()
    expect(ragApi.uploadDocument).not.toHaveBeenCalled()
  })

  it('does not offer uploads to a viewer', async () => {
    vi.mocked(authApi.me).mockResolvedValue(viewer)

    renderApp()
    fireEvent.click(await screen.findByRole('button', { name: 'Documents' }))

    await screen.findByRole('heading', { level: 1 })
    expect(screen.queryByLabelText('Choose a TXT, PDF, or DOCX file')).toBeNull()
  })
})

describe('ask', () => {
  const cachedAnswer: AskResponse = {
    status: 'supported',
    answer: 'The hotel limit is 180 USD per night.',
    citations: [
      {
        document_id: 'doc-travel',
        chunk_id: 'chunk-0123456789',
        source_path: 'travel.txt',
        retrieval_score: 0.812,
      },
    ],
    provider: 'mock',
    cache_hit: true,
    cache_status: 'semantic_hit',
    route: 'cheap',
    escalated: false,
    cost_usd: null,
    input_tokens: null,
    output_tokens: null,
  }

  it('sends the question and shows the answer, its citation and the cache badge', async () => {
    vi.mocked(authApi.me).mockResolvedValue(viewer)
    vi.mocked(ragApi.ask).mockResolvedValue(cachedAnswer)

    renderApp()
    fireEvent.click(await screen.findByRole('button', { name: 'Ask your corpus' }))
    fireEvent.change(screen.getByLabelText('Message your knowledge base'), {
      target: { value: 'What is the hotel limit?' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Send' }))

    expect(await screen.findByText('The hotel limit is 180 USD per night.', {}, { timeout: 5000 })).toBeTruthy()
    expect(vi.mocked(ragApi.ask).mock.calls[0]?.[0]).toBe('What is the hotel limit?')
    expect(screen.getByText('travel.txt')).toBeTruthy()
    expect(screen.getByText(/semantic cache/)).toBeTruthy()
  })

  it('shows an insufficient-evidence answer as such', async () => {
    vi.mocked(authApi.me).mockResolvedValue(viewer)
    vi.mocked(ragApi.ask).mockResolvedValue({
      ...cachedAnswer,
      status: 'insufficient_evidence',
      answer: "I don't have enough evidence in the indexed documents to answer this question.",
      citations: [],
      cache_hit: false,
      cache_status: 'miss',
    })

    renderApp()
    fireEvent.click(await screen.findByRole('button', { name: 'Ask your corpus' }))
    fireEvent.change(screen.getByLabelText('Message your knowledge base'), {
      target: { value: 'What is the rate limit for Atlas API v4?' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Send' }))

    expect(await screen.findByText('Not enough evidence')).toBeTruthy()
    expect(screen.getByText('No citations were returned for this response.')).toBeTruthy()
  })
})

describe('document permission editing', () => {
  async function openAccessEditor() {
    vi.mocked(authApi.me).mockResolvedValue(admin)
    vi.mocked(ragApi.listDocuments).mockResolvedValue(documentList(['travel.txt']))
    vi.mocked(authApi.listUsers).mockResolvedValue([admin, viewer])
    vi.mocked(authApi.getDocumentPermissions).mockResolvedValue([
      { user_id: 'someone-else', can_read: true, can_edit: false },
    ])
    vi.mocked(authApi.setDocumentPermissions).mockResolvedValue(undefined)

    renderApp()
    fireEvent.click(await screen.findByRole('button', { name: 'Team & access' }))
    const panel = (await screen.findByRole('heading', { name: 'Document access' })).closest('section')!
    const scope = within(panel as HTMLElement)
    fireEvent.change(scope.getByLabelText('Document'), { target: { value: 'travel.txt' } })
    await scope.findByRole('option', { name: 'Vera Viewer · VIEWER' })
    fireEvent.change(scope.getByLabelText('User'), { target: { value: viewer.id } })
    await scope.findByRole('button', { name: 'Save access' })
    return scope
  }

  it('grants edit access, which implies read, and keeps other users grants', async () => {
    const scope = await openAccessEditor()
    const read = scope.getByLabelText('Read') as HTMLInputElement
    const edit = scope.getByLabelText('Edit') as HTMLInputElement
    expect(read.checked).toBe(false)

    fireEvent.click(edit)
    expect(read.checked).toBe(true)
    fireEvent.click(scope.getByRole('button', { name: 'Save access' }))

    await waitFor(() => expect(authApi.setDocumentPermissions).toHaveBeenCalledOnce())
    expect(authApi.setDocumentPermissions).toHaveBeenCalledWith('travel.txt', [
      { user_id: 'someone-else', can_read: true, can_edit: false },
      { user_id: viewer.id, can_read: true, can_edit: true },
    ])
    expect(await screen.findByText('Document access updated.')).toBeTruthy()
  })

  it('removes a user grant when read is cleared', async () => {
    vi.mocked(authApi.getDocumentPermissions).mockResolvedValue([])
    const scope = await openAccessEditor()
    vi.mocked(authApi.getDocumentPermissions).mockResolvedValue([
      { user_id: viewer.id, can_read: true, can_edit: false },
    ])
    fireEvent.click(scope.getByLabelText('Read'))
    fireEvent.click(scope.getByLabelText('Read'))
    fireEvent.click(scope.getByRole('button', { name: 'Save access' }))

    await waitFor(() => expect(authApi.setDocumentPermissions).toHaveBeenCalledOnce())
    const sent = vi.mocked(authApi.setDocumentPermissions).mock.calls[0]?.[1] ?? []
    expect(sent.some((grant) => grant.user_id === viewer.id)).toBe(false)
  })

  it('shows the API error when saving fails', async () => {
    const scope = await openAccessEditor()
    vi.mocked(authApi.setDocumentPermissions).mockRejectedValue(new Error('Permission update failed.'))

    fireEvent.click(scope.getByLabelText('Read'))
    fireEvent.click(scope.getByRole('button', { name: 'Save access' }))

    expect((await screen.findByRole('alert')).textContent).toContain('Permission update failed.')
  })
})
