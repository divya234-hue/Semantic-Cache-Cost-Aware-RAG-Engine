import { Moon, RefreshCw, Sun, UserRound } from 'lucide-react'
import type { AuthUser } from '../api'
import type { Theme } from '../types'

interface TopbarProps {
  user: AuthUser
  title: string
  environment: string
  theme: Theme
  refreshing: boolean
  onOpenProfile: () => void
  onToggleTheme: () => void
  onRefresh: () => void
}

export function Topbar({
  user,
  title,
  environment,
  theme,
  refreshing,
  onOpenProfile,
  onToggleTheme,
  onRefresh,
}: TopbarProps) {
  const nextTheme = theme === 'light' ? 'dark' : 'light'
  return (
    <header className="topbar">
      <div className="breadcrumbs">
        <span>Workspace</span>
        <span className="breadcrumb-separator">/</span>
        <strong>{title}</strong>
      </div>
      <div className="topbar__actions">
        <span className="environment-badge">{environment}</span>
        <button
          className="profile-button"
          type="button"
          onClick={onOpenProfile}
          aria-label="Open your profile"
        >
          <UserRound size={15} />
          <span>{user.display_name}</span>
        </button>
        <button
          className="icon-button"
          type="button"
          onClick={onToggleTheme}
          aria-label={`Switch to ${nextTheme} theme`}
          title={`Switch to ${nextTheme} theme`}
        >
          {theme === 'light' ? <Moon size={16} /> : <Sun size={16} />}
        </button>
        <button
          className="icon-button"
          type="button"
          onClick={onRefresh}
          disabled={refreshing}
          aria-label="Refresh workspace data"
          title="Refresh workspace data"
        >
          <RefreshCw size={16} className={refreshing ? 'spin' : ''} />
        </button>
      </div>
    </header>
  )
}
