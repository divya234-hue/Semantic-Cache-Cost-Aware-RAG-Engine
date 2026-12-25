import { useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { useEffect } from 'react'
import { authApi, getApiErrorMessage } from './api'
import type { AuthUser } from './api'
import { AuthPage } from './pages/AuthPage'
import { Workspace } from './Workspace'
import './App.css'

// Keep the mounted auth query so its observer re-renders, then drop the previous user's data.
function endSession(queryClient: QueryClient) {
  queryClient.setQueryData(['auth-user'], null)
  queryClient.removeQueries({ predicate: (query) => query.queryKey[0] !== 'auth-user' })
}

function App() {
  const queryClient = useQueryClient()
  const userQuery = useQuery<AuthUser | null>({
    queryKey: ['auth-user'],
    queryFn: async () => authApi.me(),
    retry: false,
    refetchOnWindowFocus: false,
  })

  useEffect(() => {
    const handleExpired = () => endSession(queryClient)
    window.addEventListener('rag-session-expired', handleExpired)
    return () => window.removeEventListener('rag-session-expired', handleExpired)
  }, [queryClient])

  if (userQuery.isLoading) {
    return <main className="auth-page"><div className="state-card"><span className="loader" />Checking session…</div></main>
  }
  if (userQuery.data) {
    return (
      <Workspace
        user={userQuery.data}
        onLogout={() => {
          void authApi.logout().catch(() => undefined).finally(() => {
            endSession(queryClient)
          })
        }}
      />
    )
  }
  const authStatus = (
    userQuery.error as { response?: { status?: number } } | null
  )?.response?.status
  if (userQuery.error && authStatus !== 401) {
    return (
      <main className="auth-page">
        <section className="auth-card">
          <h1>Unable to reach the authentication service</h1>
          <p className="page-intro__copy">{getApiErrorMessage(userQuery.error)}</p>
          <button className="button button--primary" type="button" onClick={() => void userQuery.refetch()}>
            Try again
          </button>
        </section>
      </main>
    )
  }
  return (
    <AuthPage
      onAuthenticated={(user) => {
        queryClient.setQueryData(['auth-user'], user)
      }}
    />
  )
}

export default App
