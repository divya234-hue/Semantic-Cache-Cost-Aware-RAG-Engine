import { getApiErrorMessage } from '../api'
import type { AuthUser, DocumentListResponse } from '../api'
import type { TeamAdmin } from '../hooks/useTeamAdmin'

interface TeamPageProps {
  user: AuthUser
  documents: DocumentListResponse | undefined
  team: TeamAdmin
}

export function TeamPage({ user, documents, team }: TeamPageProps) {
  const { teamUsersQuery, documentPermissionsQuery } = team
  return (
    <section className="page-section">
      <div className="page-intro">
        <div>
          <p className="eyebrow">Tenant administration</p>
          <h1>Team & access</h1>
          <p className="page-intro__copy">Manage tenant accounts and document-level access.</p>
        </div>
      </div>
      {team.teamMessage && <div className="notice notice--success" role="status">{team.teamMessage}</div>}
      {team.teamError && <div className="notice notice--error" role="alert">{team.teamError}</div>}
      <div className="team-grid">
        <section className="panel team-panel">
          <h2>Add a team member</h2>
          <form className="profile-password-form" onSubmit={(event) => void team.handleCreateUser(event)}>
            <label>
              Name
              <input value={team.newUserName} onChange={(event) => team.setNewUserName(event.target.value)} maxLength={120} required />
            </label>
            <label>
              Email
              <input type="email" value={team.newUserEmail} onChange={(event) => team.setNewUserEmail(event.target.value)} maxLength={320} required />
            </label>
            <label>
              Temporary password
              <input type="password" value={team.newUserPassword} onChange={(event) => team.setNewUserPassword(event.target.value)} minLength={12} maxLength={128} required />
            </label>
            <label>
              Role
              <select value={team.newUserRole} onChange={(event) => team.setNewUserRole(event.target.value as AuthUser['role'])}>
                <option value="EDITOR">Editor</option>
                <option value="VIEWER">Viewer</option>
                <option value="ADMIN">Admin</option>
              </select>
            </label>
            <button className="button button--primary" type="submit">Create user</button>
          </form>
        </section>
        <section className="panel team-panel">
          <h2>Tenant users</h2>
          {teamUsersQuery.isLoading ? (
            <div className="state-card" role="status">Loading users…</div>
          ) : teamUsersQuery.error ? (
            <div className="notice notice--error" role="alert">{getApiErrorMessage(teamUsersQuery.error)}</div>
          ) : (
            <ul className="team-user-list">
              {(teamUsersQuery.data ?? []).map((member) => (
                <li key={member.id}>
                  <span><strong>{member.display_name}</strong><small>{member.email}{member.is_active ? '' : ' · inactive'}</small></span>
                  <select
                    aria-label={`Role for ${member.email}`}
                    value={member.role}
                    disabled={!member.is_active}
                    onChange={(event) => void team.handleRoleChange(member.id, event.target.value as AuthUser['role'])}
                  >
                    <option value="ADMIN">Admin</option>
                    <option value="EDITOR">Editor</option>
                    <option value="VIEWER">Viewer</option>
                  </select>
                  {member.id !== user.id && member.is_active && (
                    <button className="text-action" type="button" onClick={() => void team.handleDeactivateUser(member.id)}>
                      Deactivate
                    </button>
                  )}
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
      <section className="panel team-panel document-access-panel">
        <h2>Document access</h2>
        <p className="panel-description">Grant read or edit access to active users in this tenant. Owners and admins retain their existing permissions.</p>
        <div className="team-access-controls">
          <label>
            Document
            <select value={team.selectedDocument} onChange={(event) => team.setSelectedDocument(event.target.value)}>
              <option value="">Choose a document</option>
              {(documents?.documents ?? []).map((document) => (
                <option key={document.path} value={document.path}>{document.name}</option>
              ))}
            </select>
          </label>
          <label>
            User
            <select value={team.selectedPermissionUser} onChange={(event) => team.setSelectedPermissionUser(event.target.value)}>
              <option value="">Choose a user</option>
              {(teamUsersQuery.data ?? []).filter((member) => member.is_active && member.id !== user.id).map((member) => (
                <option key={member.id} value={member.id}>{member.display_name} · {member.role}</option>
              ))}
            </select>
          </label>
        </div>
        {team.selectedDocument && team.selectedPermissionUser && (
          <div className="team-permission-controls">
            {documentPermissionsQuery.isLoading ? (
              <span role="status">Loading permissions…</span>
            ) : (
              <>
                <label><input type="checkbox" checked={team.permissionCanRead} onChange={(event) => team.setPermissionCanRead(event.target.checked)} /> Read</label>
                <label><input type="checkbox" checked={team.permissionCanEdit} onChange={(event) => team.setPermissionCanEdit(event.target.checked)} /> Edit</label>
                <button className="button button--secondary" type="button" onClick={() => void team.handleSavePermissions()} disabled={documentPermissionsQuery.isLoading}>Save access</button>
              </>
            )}
          </div>
        )}
      </section>
    </section>
  )
}
