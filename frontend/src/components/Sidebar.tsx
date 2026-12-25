import {
  BookOpen,
  FileText,
  FlaskConical,
  LayoutDashboard,
  LogOut,
  MessageSquareText,
  Settings2,
  ShieldAlert,
  UserRound,
} from 'lucide-react'
import type { AuthUser, DocumentListResponse } from '../api'
import type { Page, Readiness } from '../types'

const NAV_ITEMS: { id: Page; label: string; icon: typeof LayoutDashboard }[] = [
  { id: 'dashboard', label: 'Overview', icon: LayoutDashboard },
  { id: 'documents', label: 'Documents', icon: FileText },
  { id: 'chat', label: 'Ask your corpus', icon: MessageSquareText },
  { id: 'evaluation', label: 'Evaluation', icon: FlaskConical },
  { id: 'system', label: 'System & settings', icon: Settings2 },
  { id: 'team', label: 'Team & access', icon: UserRound },
]
const ADMIN_PAGES: Page[] = ['system', 'team', 'evaluation']

interface SidebarProps {
  user: AuthUser
  page: Page
  documents: DocumentListResponse | undefined
  readiness: Readiness
  onNavigate: (page: Page) => void
  onLogout: () => void
}

export function Sidebar({ user, page, documents, readiness, onNavigate, onLogout }: SidebarProps) {
  return (
    <aside className="sidebar">
      <a
        className="brand"
        href="/"
        aria-label="RAG Studio home"
        onClick={(event) => {
          event.preventDefault()
          onNavigate('dashboard')
        }}
      >
        <span className="brand__mark"><BookOpen size={19} /></span>
        <span className="brand__copy">
          <strong>RAG Studio</strong>
          <small>Knowledge workspace</small>
        </span>
      </a>

      <div className="sidebar__label">Workspace</div>
      <nav className="main-nav" aria-label="Main navigation">
        {NAV_ITEMS
          .filter(({ id }) => !ADMIN_PAGES.includes(id) || user.role === 'ADMIN')
          .map(({ id, label, icon: Icon }) => (
          <button
            className={`nav-link ${page === id ? 'is-active' : ''}`}
            type="button"
            onClick={() => onNavigate(id)}
            key={id}
            aria-current={page === id ? 'page' : undefined}
          >
            <Icon size={17} />
            <span>{label}</span>
            {id === 'documents' && documents && (
              <span className="nav-count">{documents.total_count}</span>
            )}
          </button>
          ))}
      </nav>

      <div className="sidebar__spacer" />
      <div className="local-notice">
        <ShieldAlert size={16} aria-hidden="true" />
        <div>
          <strong>{user.role}</strong>
          <span>
            {user.email}
          </span>
        </div>
      </div>
      <button className="sidebar-logout" type="button" onClick={onLogout}>
        <LogOut size={15} /> Sign out
      </button>
      <div className="sidebar__footer">
        <span className={`status-dot ${readiness === 'ready' ? 'is-ready' : readiness === 'unavailable' ? 'is-offline' : ''}`} />
        <span>
          {readiness === 'ready'
            ? 'Backend ready'
            : readiness === 'checking'
              ? 'Connecting to API…'
              : 'Backend unavailable'}
        </span>
      </div>
    </aside>
  )
}
