import { AlertCircle, Check, CheckCircle2, Copy, FileText } from 'lucide-react'
import { lazy, Suspense } from 'react'
import type { AskResponse } from '../api'

const MarkdownAnswer = lazy(() => import('./MarkdownAnswer'))

interface AnswerCardProps {
  result: AskResponse
  onCopy?: () => void
  copied?: boolean
}

export function AnswerCard({ result, onCopy, copied = false }: AnswerCardProps) {
  const supported = result.status === 'supported'

  return (
    <section className="answer-card" aria-live="polite">
      <div className={`answer-card__status ${supported ? 'is-supported' : 'is-insufficient'}`}>
        {supported ? <CheckCircle2 size={17} /> : <AlertCircle size={17} />}
        <span>{supported ? 'Evidence found' : 'Not enough evidence'}</span>
        <span className="provider-badge">
          Provider · {result.selected_provider ?? result.provider}
          {(result.selected_model ?? result.model) ? ` · ${result.selected_model ?? result.model}` : ''}
          {result.selected_tier && result.selected_tier !== 'not_required'
            ? ` · ${result.selected_tier}`
            : ''}
          {result.cache_hit
            ? ` · ${result.cache_status === 'exact_hit' ? 'exact' : 'semantic'} cache`
            : ''}
        </span>
      </div>
      <div className="answer-card__body">
        <div className="answer-card__text">
          <Suspense fallback={<p className="markdown-loading">Rendering answer…</p>}>
            <MarkdownAnswer answer={result.answer} />
          </Suspense>
        </div>
        {onCopy && (
          <button
            className="button button--secondary button--copy"
            type="button"
            onClick={onCopy}
          >
            {copied ? <Check size={15} /> : <Copy size={15} />}
            {copied ? 'Copied' : 'Copy answer'}
          </button>
        )}
      </div>
      <p className="answer-card__metadata">
        Route · {result.route}
        {result.escalated ? ' · escalated' : ''}
        {' · Cost '}
        {result.cost_usd === null || result.cost_usd === undefined
          ? 'unknown'
          : `${new Intl.NumberFormat(undefined, {
              style: 'currency',
              currency: 'USD',
              maximumFractionDigits: 6,
            }).format(result.cost_usd)} (${result.cost_status ?? 'estimated'})`}
        {' · Tokens '}
        {result.input_tokens === null || result.input_tokens === undefined
          ? 'unknown'
          : `${result.input_tokens.toLocaleString()} in / ${result.output_tokens?.toLocaleString() ?? 'unknown'} out`}
        {result.response_latency_ms !== null && result.response_latency_ms !== undefined
          ? ` · response ${Math.round(result.response_latency_ms)} ms`
          : ''}
        {result.generation_latency_ms !== null && result.generation_latency_ms !== undefined
          ? ` · generation ${Math.round(result.generation_latency_ms)} ms`
          : ''}
        {result.routing_reason ? ` · ${result.routing_reason.replaceAll('_', ' ')}` : ''}
        {result.fallback_applied ? ' · fallback applied' : ''}
      </p>

      {result.citations.length > 0 ? (
        <div className="citation-list">
          <h3>Sources</h3>
          {result.citations.map((citation) => (
            <article className="citation" key={citation.chunk_id}>
              <span className="citation__icon" aria-hidden="true">
                <FileText size={16} />
              </span>
              <div className="citation__content">
                <strong>{citation.source_path}</strong>
                <small>
                  Chunk {citation.chunk_id.slice(0, 8)} · retrieval score{' '}
                  {citation.retrieval_score.toFixed(3)}
                </small>
              </div>
            </article>
          ))}
        </div>
      ) : (
        <p className="answer-card__empty-source">No citations were returned for this response.</p>
      )}
    </section>
  )
}
