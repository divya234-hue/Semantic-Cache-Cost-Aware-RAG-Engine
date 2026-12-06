import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Activity, CircleHelp, FlaskConical, Gauge, Play, RefreshCw } from 'lucide-react'
import { getApiErrorMessage, ragApi } from '../api'
import type { EvaluationRunDetail } from '../api'
import { MetricCard } from './MetricCard'

function metricText(value: number | null | undefined, digits = 3): string {
  return typeof value === 'number' && Number.isFinite(value) ? value.toFixed(digits) : '—'
}

function currencyText(value: number | null | undefined): string {
  return typeof value === 'number' && Number.isFinite(value)
    ? new Intl.NumberFormat(undefined, {
        style: 'currency',
        currency: 'USD',
        maximumFractionDigits: 6,
      }).format(value)
    : 'Unknown'
}

function totalLatency(run: EvaluationRunDetail | undefined): number | null {
  const value = run?.latency?.total_ms?.mean_ms
  return typeof value === 'number' ? value : null
}

export function EvaluationPage() {
  const queryClient = useQueryClient()
  const [selectedDataset, setSelectedDataset] = useState('')
  const [selectedRun, setSelectedRun] = useState<string | null>(null)
  const [topK, setTopK] = useState(5)
  const [compareCache, setCompareCache] = useState(true)
  const [compareRetrieval, setCompareRetrieval] = useState(false)

  const healthQuery = useQuery({
    queryKey: ['evaluation-health'],
    queryFn: ragApi.getEvaluationHealth,
    retry: false,
  })
  const datasetsQuery = useQuery({
    queryKey: ['evaluation-datasets'],
    queryFn: ragApi.getEvaluationDatasets,
    retry: false,
  })
  const runsQuery = useQuery({
    queryKey: ['evaluation-runs'],
    queryFn: () => ragApi.getEvaluationRuns(),
    retry: false,
  })
  const metricsQuery = useQuery({
    queryKey: ['evaluation-metrics'],
    queryFn: ragApi.getEvaluationMetrics,
    retry: false,
  })
  const currentRunId = selectedRun ?? runsQuery.data?.[0]?.run_id ?? null
  const detailQuery = useQuery({
    queryKey: ['evaluation-run', currentRunId],
    queryFn: () => ragApi.getEvaluationRun(currentRunId ?? ''),
    enabled: Boolean(currentRunId),
    retry: false,
  })
  const runMutation = useMutation({
    mutationFn: ragApi.runEvaluation,
    onSuccess: async (run) => {
      setSelectedRun(run.run_id)
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['evaluation-runs'] }),
        queryClient.invalidateQueries({ queryKey: ['evaluation-metrics'] }),
        queryClient.invalidateQueries({ queryKey: ['evaluation-run', run.run_id] }),
      ])
    },
  })

  const datasets = datasetsQuery.data ?? []
  const datasetId = selectedDataset || datasets[0]?.dataset_id || ''
  const run = detailQuery.data ?? (runMutation.isSuccess ? runMutation.data : undefined)
  const retrievalAtK = run?.retrieval?.[String(topK)]
  const cacheError = runMutation.error
    ? getApiErrorMessage(runMutation.error)
    : null
  const queryError = [healthQuery, datasetsQuery, runsQuery, metricsQuery]
    .map((query) => query.error)
    .find(Boolean)

  function startRun() {
    if (!datasetId) return
    runMutation.mutate({
      dataset_id: datasetId,
      k_values: [1, 3, 5],
      compare_cache: compareCache,
      compare_retrieval: compareRetrieval,
    })
  }

  return (
    <section className="page-section">
      <div className="page-intro">
        <div>
          <p className="eyebrow">Quality & reproducibility</p>
          <h1>RAG evaluation</h1>
          <p className="page-intro__copy">
            Run the configured benchmark against an isolated copy of its dataset and inspect measured results.
          </p>
        </div>
        <div className={`api-status ${healthQuery.data?.status === 'ready' ? 'is-ready' : 'is-offline'}`}>
          <span className="status-dot" />
          {healthQuery.isLoading ? 'Checking evaluator' : healthQuery.data?.status === 'ready' ? 'Evaluator ready' : 'Evaluator unavailable'}
        </div>
      </div>

      {queryError && (
        <div className="notice notice--error" role="alert">{getApiErrorMessage(queryError)}</div>
      )}
      {cacheError && <div className="notice notice--error" role="alert">{cacheError}</div>}

      <div className="system-metrics">
        <MetricCard
          label="Evaluation runs"
          value={metricsQuery.data ? String(metricsQuery.data.run_count) : '—'}
          description="Tenant-scoped runs retained in the evaluation database"
          icon={Activity}
        />
        <MetricCard
          label="Completed cases"
          value={metricsQuery.data ? String(metricsQuery.data.successful_cases) : '—'}
          description={metricsQuery.data ? `${metricsQuery.data.failed_cases} failed cases` : 'Actual completed runs'}
          icon={FlaskConical}
        />
        <MetricCard
          label="Datasets available"
          value={healthQuery.data ? String(healthQuery.data.dataset_count) : '—'}
          description={healthQuery.data ? `Maximum ${healthQuery.data.maximum_cases_per_run} cases per run` : 'Configured local datasets'}
          icon={Gauge}
        />
        <MetricCard
          label="Provider calls"
          value={healthQuery.data ? (healthQuery.data.provider_calls_enabled ? 'Enabled' : 'Disabled') : '—'}
          description="External generation is opt-in; disabled by default"
          icon={CircleHelp}
        />
      </div>

      <section className="panel evaluation-panel">
        <div className="panel-heading">
          <div>
            <p className="eyebrow">New benchmark</p>
            <h2>Run an evaluation</h2>
          </div>
          <FlaskConical size={19} className="muted-icon" />
        </div>
        {datasetsQuery.isLoading ? (
          <div className="state-card" role="status"><span className="loader" />Loading datasets…</div>
        ) : datasets.length === 0 ? (
          <div className="state-card state-card--empty">
            <strong>No datasets are configured</strong>
            <span>Add a validated JSON or JSONL benchmark under the backend evaluation dataset directory.</span>
          </div>
        ) : (
          <div className="evaluation-controls">
            <label>
              Dataset
              <select value={datasetId} onChange={(event) => setSelectedDataset(event.target.value)}>
                {datasets.map((dataset) => (
                  <option key={dataset.dataset_id} value={dataset.dataset_id}>
                    {dataset.name} · {dataset.case_count} cases{dataset.synthetic ? ' · synthetic' : ''}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Inspect results at K
              <select value={topK} onChange={(event) => setTopK(Number(event.target.value))}>
                {[1, 3, 5].map((value) => <option key={value} value={value}>Top {value}</option>)}
              </select>
            </label>
            <label className="evaluation-checkbox">
              <input
                type="checkbox"
                checked={compareCache}
                onChange={(event) => setCompareCache(event.target.checked)}
              />
              Compare cache replay and bypass
            </label>
            <label className="evaluation-checkbox">
              <input
                type="checkbox"
                checked={compareRetrieval}
                onChange={(event) => setCompareRetrieval(event.target.checked)}
              />
              Compare baseline and retrieval intelligence
            </label>
            <button
              className="button button--primary"
              type="button"
              onClick={startRun}
              disabled={!datasetId || runMutation.isPending || healthQuery.data?.status !== 'ready'}
            >
              {runMutation.isPending ? <><RefreshCw size={15} className="spin" /> Running…</> : <><Play size={15} /> Run evaluation</>}
            </button>
          </div>
        )}
        {runMutation.isPending && (
          <div className="notice notice--info" role="status">
            Evaluation is running synchronously. Its temporary vector index is isolated from tenant documents and the live cache.
          </div>
        )}
        <div className="notice notice--info">
          Answer metrics are lexical heuristics, not proof of factual correctness or groundedness. Provider calls are disabled unless explicitly enabled in backend configuration.
        </div>
      </section>

      <section className="evaluation-grid">
        <section className="panel evaluation-history">
          <div className="panel-heading">
            <div><p className="eyebrow">History</p><h2>Recent runs</h2></div>
            <button
              className="icon-button"
              type="button"
              aria-label="Refresh evaluation history"
              onClick={() => {
                void queryClient.invalidateQueries({ queryKey: ['evaluation-runs'] })
                void queryClient.invalidateQueries({ queryKey: ['evaluation-metrics'] })
              }}
            >
              <RefreshCw size={15} />
            </button>
          </div>
          {runsQuery.isLoading ? (
            <div className="state-card" role="status"><span className="loader" />Loading run history…</div>
          ) : runsQuery.data?.length ? (
            <ul className="evaluation-run-list">
              {runsQuery.data.map((item) => (
                <li key={item.run_id}>
                  <button
                    className={currentRunId === item.run_id ? 'evaluation-run is-selected' : 'evaluation-run'}
                    type="button"
                    onClick={() => setSelectedRun(item.run_id)}
                  >
                    <span><strong>{item.dataset_id}</strong><small>{new Date(item.created_at).toLocaleString()}</small></span>
                    <span className="evaluation-run__status">{item.status}</span>
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <div className="state-card state-card--empty">
              <strong>No evaluation results yet</strong>
              <span>Run a dataset benchmark to populate this tenant-scoped history.</span>
            </div>
          )}
        </section>

        <section className="panel evaluation-result">
          <div className="panel-heading">
            <div><p className="eyebrow">Measured output</p><h2>{run ? `${run.dataset_id} · ${run.status}` : 'Run details'}</h2></div>
          </div>
          {detailQuery.isLoading ? (
            <div className="state-card" role="status"><span className="loader" />Loading run details…</div>
          ) : detailQuery.error ? (
            <div className="notice notice--error" role="alert">{getApiErrorMessage(detailQuery.error)}</div>
          ) : run ? (
            <>
              <div className="evaluation-result__metrics">
                <div><span>Cases</span><strong>{run.success_count} / {run.success_count + run.failure_count}</strong></div>
                <div><span>Recall@{topK}</span><strong>{metricText(retrievalAtK?.recall)}</strong></div>
                <div><span>MRR@{topK}</span><strong>{metricText(retrievalAtK?.mrr)}</strong></div>
                <div><span>Mean total latency</span><strong>{totalLatency(run) === null ? '—' : `${metricText(totalLatency(run), 1)} ms`}</strong></div>
                <div><span>Estimated cost</span><strong>{currencyText(run.cost?.estimated_total_usd)}</strong></div>
                <div><span>Actual cost</span><strong>{currencyText(run.cost?.actual_cost_usd)}</strong></div>
              </div>
              <div className="evaluation-result__section">
                <strong>Answer quality heuristics</strong>
                <pre>{JSON.stringify(run.answer_quality ?? {}, null, 2)}</pre>
              </div>
              {run.retrieval_comparison && (
                <div className="evaluation-result__section">
                  <strong>Baseline vs retrieval intelligence</strong>
                  <pre>
                    {JSON.stringify(
                      {
                        metrics: run.retrieval_comparison.metrics,
                        delta_intelligent_minus_baseline:
                          run.retrieval_comparison.delta_intelligent_minus_baseline,
                        latency: run.retrieval_comparison.latency,
                        embedding_input_tokens:
                          run.retrieval_comparison.embedding_input_tokens,
                        additional_embedding_input_tokens:
                          run.retrieval_comparison.additional_embedding_input_tokens,
                        estimated_embedding_cost_usd:
                          run.retrieval_comparison.estimated_embedding_cost_usd,
                        embedding_cost_status:
                          run.retrieval_comparison.embedding_cost_status,
                      },
                      null,
                      2,
                    )}
                  </pre>
                </div>
              )}
              <div className="evaluation-result__section">
                <strong>Stage availability</strong>
                <div className="evaluation-stage-list">
                  {Object.entries(run.stage_availability ?? {}).map(([stage, status]) => (
                    <span key={stage}><code>{stage}</code><b>{status}</b></span>
                  ))}
                </div>
              </div>
              <div className="notice notice--info">
                Estimated and actual costs are reported separately. Unknown values stay unknown; unavailable pipeline stages are not scored.
              </div>
            </>
          ) : (
            <div className="state-card state-card--empty">
              <strong>Select or run a benchmark</strong>
              <span>Retrieval, answer heuristics, latency, cache, and routing results appear here after execution.</span>
            </div>
          )}
        </section>
      </section>
    </section>
  )
}
