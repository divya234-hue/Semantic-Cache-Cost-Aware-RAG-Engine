import {
  Activity,
  ArrowRight,
  CheckCircle2,
  Clock3,
  Database,
  FileText,
  MessageSquareText,
  Sparkles,
  Zap,
} from 'lucide-react'
import { MetricCard } from '../components/MetricCard'
import type { WorkspaceData } from '../hooks/useWorkspaceData'
import { formatNumber } from '../lib/format'
import type { ActivityItem, Page } from '../types'

interface DashboardPageProps {
  data: WorkspaceData
  activity: ActivityItem[]
  onNavigate: (page: Page) => void
}

export function DashboardPage({ data, activity, onNavigate }: DashboardPageProps) {
  const { documents, metrics, cacheStats, settings, readiness } = data
  return (
    <div className="dashboard-page">
      <section className="dashboard-hero">
        <div>
          <p className="eyebrow">Knowledge workspace</p>
          <h1>Good to see you.</h1>
          <p className="page-intro__copy">
            Your documents, retrieval activity, and system status at a glance.
          </p>
        </div>
        <div className="hero-actions">
          <button className="button button--secondary" type="button" onClick={() => onNavigate('documents')}>
            <FileText size={15} /> Manage documents
          </button>
          <button className="button button--primary" type="button" onClick={() => onNavigate('chat')}>
            <Sparkles size={15} /> Ask a question
          </button>
        </div>
      </section>

      {data.metricsError && (
        <div className="notice notice--warning" role="status">
          Metrics are not available yet: {data.metricsError}
        </div>
      )}
      {data.documentsError && (
        <div className="notice notice--warning" role="status">
          Document count is not available yet: {data.documentsError}
        </div>
      )}

      <div className="overview-grid">
        <MetricCard
          label="Total documents"
          value={documents ? formatNumber(documents.total_count) : '—'}
          description="Files in the current tenant corpus"
          icon={FileText}
        />
        <MetricCard
          label="Indexed documents"
          value={metrics ? formatNumber(metrics.indexed_documents) : '—'}
          description={metrics ? `${formatNumber(metrics.indexed_chunks)} indexed passages` : 'Reported by the RAG service'}
          icon={Database}
        />
        <MetricCard
          label="Questions asked"
          value={metrics ? formatNumber(metrics.total_requests) : '—'}
          description="Requests in retained metrics history"
          icon={MessageSquareText}
        />
        <MetricCard
          label="Cache hit rate"
          value={metrics ? `${metrics.cache_hit_rate}%` : '—'}
          description={cacheStats ? `${formatNumber(cacheStats.hits)} hits · ${formatNumber(cacheStats.misses)} misses` : 'Reported by the cache metrics'}
          icon={Zap}
        />
      </div>

      <div className="dashboard-grid">
        <section className="panel activity-panel">
          <div className="panel-heading">
            <div>
              <p className="eyebrow">This session</p>
              <h2>Recent activity</h2>
            </div>
            <Clock3 size={17} className="muted-icon" />
          </div>
          {activity.length === 0 ? (
            <div className="activity-empty">
              <span className="empty-icon"><Activity size={20} /></span>
              <strong>No activity in this session</strong>
              <span>Uploads and answered questions will appear here.</span>
            </div>
          ) : (
            <ul className="activity-list">
              {activity.slice(0, 5).map((item) => (
                <li className="activity-item" key={item.id}>
                  <span className={`activity-item__icon activity-item__icon--${item.icon}`}>
                    {item.icon === 'upload' ? <FileText size={15} /> : <MessageSquareText size={15} />}
                  </span>
                  <span className="activity-item__copy">
                    <strong>{item.title}</strong>
                    <small title={item.detail}>{item.detail}</small>
                  </span>
                  <time>{item.time.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })}</time>
                </li>
              ))}
            </ul>
          )}
          <p className="panel-footnote">Session-only activity; no activity feed API is available.</p>
        </section>

        <section className="panel health-panel">
          <div className="panel-heading">
            <div>
              <p className="eyebrow">Live configuration</p>
              <h2>System status</h2>
            </div>
            <Activity size={17} className="muted-icon" />
          </div>
          <div className="health-list">
            <div className="health-row">
              <span className={`health-row__icon ${readiness === 'ready' ? 'is-good' : readiness === 'unavailable' ? 'is-bad' : ''}`}>
                <CheckCircle2 size={16} />
              </span>
              <span><strong>API & vector readiness</strong><small>Combined backend readiness check</small></span>
              <b className={`health-value ${readiness === 'ready' ? 'is-good' : readiness === 'unavailable' ? 'is-bad' : ''}`}>
                {readiness === 'ready' ? 'Ready' : readiness === 'checking' ? 'Checking' : 'Unavailable'}
              </b>
            </div>
            <div className="health-row">
              <span className={`health-row__icon ${cacheStats?.enabled ? 'is-good' : ''}`}><Zap size={16} /></span>
              <span><strong>Semantic cache</strong><small>{cacheStats ? `${formatNumber(cacheStats.total_entries)} current entries` : data.cacheError ? 'Status unavailable' : 'Loading status'}</small></span>
              <b className="health-value">{cacheStats ? (cacheStats.enabled ? 'Enabled' : 'Disabled') : '—'}</b>
            </div>
            <div className="health-row">
              <span className="health-row__icon"><Sparkles size={16} /></span>
              <span><strong>Answer provider</strong><small>{settings?.llm_provider ? 'Configured by backend' : data.settingsError ? 'Configuration unavailable' : 'Loading configuration'}</small></span>
              <b className="health-value">{settings?.llm_provider ?? '—'}</b>
            </div>
            <div className="health-row">
              <span className="health-row__icon"><Database size={16} /></span>
              <span><strong>Embedding model</strong><small>{settings ? `${formatNumber(settings.embedding_dimension)} dimensions` : 'Backend-reported settings'}</small></span>
              <b className="health-value health-value--model">{settings?.embedding_model ?? '—'}</b>
            </div>
          </div>
          <button className="text-action" type="button" onClick={() => onNavigate('system')}>
            View system details <ArrowRight size={14} />
          </button>
        </section>
      </div>
    </div>
  )
}
