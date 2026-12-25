import type { AuthUser } from '../api'
import type { PasswordChange } from '../hooks/usePasswordChange'

interface ProfilePageProps {
  user: AuthUser
  password: PasswordChange
  onLogout: () => void
}

export function ProfilePage({ user, password, onLogout }: ProfilePageProps) {
  return (
    <section className="page-section">
      <div className="page-intro">
        <div>
          <p className="eyebrow">Account</p>
          <h1>Your profile</h1>
          <p className="page-intro__copy">Manage your account and active session.</p>
        </div>
      </div>
      <section className="panel profile-panel">
        <dl className="profile-details">
          <div><dt>Name</dt><dd>{user.display_name}</dd></div>
          <div><dt>Email</dt><dd>{user.email}</dd></div>
          <div><dt>Role</dt><dd>{user.role}</dd></div>
          <div><dt>Tenant</dt><dd>{user.tenant_id}</dd></div>
        </dl>
        <form className="profile-password-form" onSubmit={(event) => void password.handleChangePassword(event)}>
          <h2>Change password</h2>
          <label>
            Current password
            <input
              type="password"
              autoComplete="current-password"
              value={password.currentPassword}
              onChange={(event) => password.setCurrentPassword(event.target.value)}
              required
            />
          </label>
          <label>
            New password
            <input
              type="password"
              autoComplete="new-password"
              minLength={12}
              maxLength={128}
              value={password.newPassword}
              onChange={(event) => password.setNewPassword(event.target.value)}
              required
            />
          </label>
          {password.passwordMessage && <div className="notice notice--success" role="status">{password.passwordMessage}</div>}
          {password.passwordError && <div className="notice notice--error" role="alert">{password.passwordError}</div>}
          <button className="button button--primary" type="submit">Update password</button>
        </form>
        <button className="button button--secondary" type="button" onClick={onLogout}>Sign out</button>
      </section>
    </section>
  )
}
