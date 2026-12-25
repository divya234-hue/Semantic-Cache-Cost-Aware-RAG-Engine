import { Activity, Database, FileText, Gauge, Settings2, ShieldAlert, Zap } from 'lucide-react'
import { ApiStatus } from '../components/ApiStatus'
import { MetricCard } from '../components/MetricCard'
import { SettingRow } from '../components/SettingRow'
import type { WorkspaceData } from '../hooks/useWorkspaceData'
import { formatCurrency, formatNumber } from '../lib/format'

const price = (value: number | null) => (value === null ? 'Unknown' : formatCurrency(value))

export function SystemPage({ data }: { data: WorkspaceData }) {
  const { metrics, cacheStats, settings, metricsError, cacheError, settingsError } = data
  return (
    <section className="page-section">
      <div className="page-intro">
        <div>
          <p className="eyebrow">Operations</p>
          <h1>System & settings</h1>
          <p className="page-intro__copy">Runtime metrics and read-only configuration reported by the backend.</p>
        </div>
        <ApiStatus readiness={data.readiness} />
      </div>

      <div className="system-layout">
        <section>
          <div className="section-title">
            <div><p className="eyebrow">Runtime</p><h2>API metrics</h2></div>
            {data.refreshing && <span className="muted-label">Refreshing…</span>}
          </div>
          {metricsError ? (
            <div className="notice notice--error" role="alert">{metricsError}</div>
          ) : (
            <div className="system-metrics">
              <MetricCard label="Ask requests" value={metrics ? formatNumber(metrics.total_requests) : '—'} description="Bounded request history stored in SQLite" icon={Activity} />
              <MetricCard label="Average latency" value={metrics ? `${metrics.avg_latency_ms.toFixed(1)} ms` : '—'} description={metrics ? `P50 ${metrics.p50_latency_ms.toFixed(1)} ms · P95 ${metrics.p95_latency_ms.toFixed(1)} ms` : 'Reported by the metrics API'} icon={Gauge} />
              <MetricCard label="Indexed documents" value={metrics ? formatNumber(metrics.indexed_documents) : '—'} description={metrics ? `${formatNumber(metrics.indexed_chunks)} chunks reported` : 'Reported by the RAG service'} icon={FileText} />
              <MetricCard label="Known generation cost" value={metrics ? (metrics.total_cost_usd === null ? 'Unknown' : formatCurrency(metrics.total_cost_usd)) : '—'} description="Configured estimates from known provider tokens; actual billing is not supplied by providers" icon={Zap} />
              <MetricCard label="Provider tokens" value={metrics ? `${formatNumber(metrics.total_input_tokens)} / ${formatNumber(metrics.total_output_tokens)}` : '—'} description={metrics?.token_usage_unknown_requests ? `${formatNumber(metrics.token_usage_unknown_requests)} requests had unknown usage; input / output totals include known usage only` : 'Input / output totals from known provider-reported usage'} icon={Activity} />
            </div>
          )}
          <div className="notice notice--info">
            Metrics are tenant-scoped summaries retained in bounded SQLite history; query text and document contents are not stored.
          </div>
          {metrics?.model_usage && metrics.model_usage.length > 0 && (
            <p className="muted-label">
              Model usage · {metrics.model_usage.map((item) => `${item.provider}/${item.model} (${formatNumber(item.count)})`).join(' · ')}
            </p>
          )}
        </section>

        <section>
          <div className="section-title">
            <div><p className="eyebrow">Cache</p><h2>Cache status</h2></div>
          </div>
          {cacheError ? (
            <div className="notice notice--error" role="alert">{cacheError}</div>
          ) : (
            <div className="system-metrics">
              <MetricCard label="Configured" value={cacheStats ? (cacheStats.enabled ? 'On' : 'Off') : '—'} description="Configuration reported by the API" icon={Database} />
              <MetricCard label="Live cache entries" value={cacheStats ? formatNumber(cacheStats.total_entries) : '—'} description="For the current corpus version" icon={Database} />
              <MetricCard label="Cache hits" value={cacheStats ? formatNumber(cacheStats.hits) : '—'} description={cacheStats ? `${formatNumber(cacheStats.misses)} misses · ${metrics ? `${metrics.cache_hit_rate}% hit rate` : 'hit rate unavailable'}` : 'Reported by cache metrics'} icon={Activity} />
              <MetricCard label="Similarity threshold" value={cacheStats ? cacheStats.threshold.toFixed(2) : '—'} description={cacheStats ? `TTL ${formatNumber(cacheStats.ttl_seconds)} seconds` : 'Configuration reported by the API'} icon={Gauge} />
            </div>
          )}
          <div className="notice notice--info">
            Cache lookup is scoped to this tenant and corpus version. Uploads and corpus changes invalidate stale entries.
          </div>
        </section>

        {settingsError ? (
          <div className="notice notice--error" role="alert">{settingsError}</div>
        ) : (
          <section className="panel settings-panel">
            <div className="panel-heading">
              <div><p className="eyebrow">Configuration</p><h2>{settings?.app_name ?? 'System settings'}</h2></div>
              <Settings2 size={19} className="muted-icon" />
            </div>
            {settings ? (
              <div className="settings-grid">
                <div className="settings-group">
                  <h3>Corpus & retrieval</h3>
                  <SettingRow label="Environment" value={settings.app_env} />
                  <SettingRow label="Tenant auth" value={settings.tenant_auth_enabled ? 'Required' : 'Development-only bypass'} />
                  <SettingRow label="Corpus directory" value={settings.corpus_dir} />
                  <SettingRow label="Corpus version" value={settings.corpus_version} />
                  <SettingRow label="Embedding model" value={settings.embedding_model} />
                  <SettingRow label="Vector dimensions" value={formatNumber(settings.embedding_dimension)} />
                  <SettingRow label="Qdrant collection" value={settings.qdrant_collection} />
                  <SettingRow label="Qdrant local path" value={settings.qdrant_local_path} />
                </div>
                <div className="settings-group">
                  <h3>Provider configuration</h3>
                  <SettingRow label="Configured provider" value={settings.llm_provider} />
                  <SettingRow label="Cheap model setting" value={settings.cheap_model} />
                  <SettingRow label="Strong model setting" value={settings.strong_model} />
                  <SettingRow label="Escalation setting" value={settings.escalation_enabled ? 'Enabled' : 'Disabled'} />
                  <SettingRow label="Cheap input / output per 1M" value={`${price(settings.cheap_input_price)} / ${price(settings.cheap_output_price)}`} />
                  <SettingRow label="Strong input / output per 1M" value={`${price(settings.strong_input_price)} / ${price(settings.strong_output_price)}`} />
                  <SettingRow label="Log level" value={settings.log_level} />
                </div>
              </div>
            ) : data.loading ? (
              <div className="state-card" role="status"><span className="loader" />Loading settings…</div>
            ) : (
              <div className="state-card">Settings are not available.</div>
            )}
            <div className="notice notice--info">
              Settings are read-only in this frontend. Provider credentials are never returned or displayed; configure providers in the backend environment.
            </div>
          </section>
        )}

        <div className="notice notice--warning auth-notice">
          <ShieldAlert size={17} />
          <span>
            Your account is protected by secure, HttpOnly session cookies. The API enforces role and document permissions.
          </span>
        </div>
      </div>
    </section>
  )
}
