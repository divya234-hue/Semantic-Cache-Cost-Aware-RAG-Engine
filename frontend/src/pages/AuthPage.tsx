import { BookOpen } from 'lucide-react'
import { useState } from 'react'
import type { FormEvent } from 'react'
import { authApi, getApiErrorMessage } from '../api'
import type { AuthUser } from '../api'

export function AuthPage({ onAuthenticated }: { onAuthenticated: (user: AuthUser) => void }) {
  const [registering, setRegistering] = useState(false)
  const [email, setEmail] = useState('')
  const [displayName, setDisplayName] = useState('')
  const [tenantName, setTenantName] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError(null)
    setSubmitting(true)
    try {
      const user = registering
        ? await authApi.register({
            email,
            display_name: displayName,
            tenant_name: tenantName,
            password,
          })
        : await authApi.login(email, password)
      onAuthenticated(user)
    } catch (requestError) {
      setError(getApiErrorMessage(requestError))
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <main className="auth-page">
      <section className="auth-card">
        <div className="auth-brand"><BookOpen size={20} /><span>RAG Studio</span></div>
        <p className="eyebrow">{registering ? 'Create workspace' : 'Welcome back'}</p>
        <h1>{registering ? 'Create your account' : 'Sign in'}</h1>
        <p className="page-intro__copy">
          {registering
            ? 'Your account starts a new private tenant workspace.'
            : 'Sign in to access your tenant workspace.'}
        </p>
        <form className="auth-form" onSubmit={(event) => void submit(event)}>
          {registering && (
            <>
              <label>
                Your name
                <input
                  type="text"
                  autoComplete="name"
                  maxLength={120}
                  value={displayName}
                  onChange={(event) => setDisplayName(event.target.value)}
                  required
                />
              </label>
              <label>
                Workspace name
                <input
                  type="text"
                  maxLength={120}
                  value={tenantName}
                  onChange={(event) => setTenantName(event.target.value)}
                  required
                />
              </label>
            </>
          )}
          <label>
            Email
            <input
              type="email"
              autoComplete="email"
              maxLength={320}
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              required
            />
          </label>
          <label>
            Password
            <input
              type="password"
              autoComplete={registering ? 'new-password' : 'current-password'}
              minLength={registering ? 12 : undefined}
              maxLength={128}
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              required
            />
            {registering && <small>Use at least 12 characters.</small>}
          </label>
          {error && <div className="notice notice--error" role="alert">{error}</div>}
          <button className="button button--primary auth-submit" type="submit" disabled={submitting}>
            {submitting ? 'Please wait…' : registering ? 'Create private workspace' : 'Sign in'}
          </button>
        </form>
        <p className="auth-switch">
          {registering ? 'Already have an account?' : 'New to RAG Studio?'}
          {' '}
          <button
            type="button"
            onClick={() => {
              setError(null)
              setRegistering(!registering)
            }}
          >
            {registering ? 'Sign in' : 'Create an account'}
          </button>
        </p>
      </section>
    </main>
  )
}
