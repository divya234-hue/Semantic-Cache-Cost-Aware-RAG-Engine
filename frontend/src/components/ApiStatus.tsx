import type { Readiness } from '../types'

export function ApiStatus({ readiness }: { readiness: Readiness }) {
  return (
    <div className={`api-status ${readiness === 'ready' ? 'is-ready' : readiness === 'unavailable' ? 'is-offline' : ''}`}>
      <span className="status-dot" />
      {readiness === 'ready' ? 'API ready' : readiness === 'checking' ? 'Checking API' : 'API unavailable'}
    </div>
  )
}
