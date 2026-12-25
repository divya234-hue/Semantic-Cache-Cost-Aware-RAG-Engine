import { useState } from 'react'
import type { AuthUser } from './api'
import { EvaluationPage } from './components/EvaluationPage'
import { Sidebar } from './components/Sidebar'
import { Topbar } from './components/Topbar'
import { useActivity } from './hooks/useActivity'
import { useChat } from './hooks/useChat'
import { useDocumentActions } from './hooks/useDocumentActions'
import { usePasswordChange } from './hooks/usePasswordChange'
import { useTeamAdmin } from './hooks/useTeamAdmin'
import { useTheme } from './hooks/useTheme'
import { useWorkspaceData } from './hooks/useWorkspaceData'
import { ChatPage } from './pages/ChatPage'
import { DashboardPage } from './pages/DashboardPage'
import { DocumentsPage } from './pages/DocumentsPage'
import { ProfilePage } from './pages/ProfilePage'
import { SystemPage } from './pages/SystemPage'
import { TeamPage } from './pages/TeamPage'
import { PAGE_TITLES } from './types'
import type { Page } from './types'

/**
 * The signed-in shell. State lives in hooks called here, so it survives switching pages
 * (an unfinished chat or form is still there when the user comes back).
 */
export function Workspace({ user, onLogout }: { user: AuthUser; onLogout: () => void }) {
  const [page, setPage] = useState<Page>('dashboard')
  const { theme, toggleTheme } = useTheme()
  const data = useWorkspaceData(user)
  const { activity, recordActivity } = useActivity()
  const documentActions = useDocumentActions({
    documents: data.documents,
    refreshDashboard: data.refreshDashboard,
    recordActivity,
  })
  const chat = useChat(recordActivity)
  const team = useTeamAdmin(user)
  const password = usePasswordChange(onLogout)
  const isAdmin = user.role === 'ADMIN'

  return (
    <div className="app-shell" data-theme={theme}>
      <Sidebar
        user={user}
        page={page}
        documents={data.documents}
        readiness={data.readiness}
        onNavigate={setPage}
        onLogout={onLogout}
      />

      <main className="main-area">
        <Topbar
          user={user}
          title={PAGE_TITLES[page]}
          environment={data.settings?.app_env ?? 'LOCAL'}
          theme={theme}
          refreshing={data.refreshing}
          onOpenProfile={() => setPage('profile')}
          onToggleTheme={toggleTheme}
          onRefresh={() => void data.refreshDashboard()}
        />

        <div className="page-content">
          {data.readinessError && (
            <div className="notice notice--error" role="status">{data.readinessError}</div>
          )}
          {page === 'dashboard' && (
            <DashboardPage data={data} activity={activity} onNavigate={setPage} />
          )}
          {page === 'documents' && (
            <DocumentsPage user={user} data={data} actions={documentActions} />
          )}
          {page === 'evaluation' && isAdmin && <EvaluationPage />}
          {page === 'profile' && <ProfilePage user={user} password={password} onLogout={onLogout} />}
          {page === 'team' && isAdmin && <TeamPage user={user} documents={data.documents} team={team} />}
          {page === 'chat' && <ChatPage chat={chat} />}
          {page === 'system' && <SystemPage data={data} />}
        </div>
      </main>
    </div>
  )
}
