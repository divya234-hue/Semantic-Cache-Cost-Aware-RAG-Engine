import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import type { FormEvent } from 'react'
import { authApi, getApiErrorMessage } from '../api'
import type { AuthUser, DocumentPermission, UserCreateInput } from '../api'

interface PermissionDraft {
  key: string
  canRead: boolean
  canEdit: boolean
}

/** Tenant user management and per-document access for admins. */
export function useTeamAdmin(user: AuthUser) {
  const queryClient = useQueryClient()
  const [newUserEmail, setNewUserEmail] = useState('')
  const [newUserName, setNewUserName] = useState('')
  const [newUserPassword, setNewUserPassword] = useState('')
  const [newUserRole, setNewUserRole] = useState<AuthUser['role']>('EDITOR')
  const [teamMessage, setTeamMessage] = useState<string | null>(null)
  const [teamError, setTeamError] = useState<string | null>(null)
  const [selectedDocument, setSelectedDocument] = useState('')
  const [selectedPermissionUser, setSelectedPermissionUser] = useState('')
  const [permissionDraft, setPermissionDraft] = useState<PermissionDraft | null>(null)

  const teamUsersQuery = useQuery({
    queryKey: ['team-users'],
    queryFn: authApi.listUsers,
    enabled: user.role === 'ADMIN',
    retry: false,
  })
  const documentPermissionsQuery = useQuery({
    queryKey: ['document-permissions', selectedDocument],
    queryFn: () => authApi.getDocumentPermissions(selectedDocument),
    enabled: user.role === 'ADMIN' && Boolean(selectedDocument),
    retry: false,
  })

  // The checkboxes show the saved permission until the admin edits them for this pair.
  const draftKey = `${selectedDocument}\u0000${selectedPermissionUser}`
  const savedPermission = documentPermissionsQuery.data?.find(
    (item) => item.user_id === selectedPermissionUser,
  )
  const editing = permissionDraft?.key === draftKey ? permissionDraft : null
  const permissionCanRead = editing ? editing.canRead : (savedPermission?.can_read ?? false)
  const permissionCanEdit = editing ? editing.canEdit : (savedPermission?.can_edit ?? false)

  function setPermissionCanRead(canRead: boolean) {
    setPermissionDraft({ key: draftKey, canRead, canEdit: canRead ? permissionCanEdit : false })
  }

  function setPermissionCanEdit(canEdit: boolean) {
    setPermissionDraft({ key: draftKey, canRead: canEdit ? true : permissionCanRead, canEdit })
  }

  async function handleRoleChange(userId: string, role: AuthUser['role']) {
    setTeamMessage(null)
    setTeamError(null)
    try {
      await authApi.updateUserRole(userId, role)
      setTeamMessage('User role updated; their active sessions were revoked.')
      await queryClient.invalidateQueries({ queryKey: ['team-users'] })
    } catch (error) {
      setTeamError(getApiErrorMessage(error))
    }
  }

  async function handleDeactivateUser(userId: string) {
    if (!window.confirm('Deactivate this account and revoke its sessions?')) return
    setTeamMessage(null)
    setTeamError(null)
    try {
      await authApi.deactivateUser(userId)
      setTeamMessage('User deactivated.')
      await queryClient.invalidateQueries({ queryKey: ['team-users'] })
    } catch (error) {
      setTeamError(getApiErrorMessage(error))
    }
  }

  async function handleCreateUser(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setTeamMessage(null)
    setTeamError(null)
    try {
      const payload: UserCreateInput = {
        email: newUserEmail,
        display_name: newUserName,
        password: newUserPassword,
        role: newUserRole,
      }
      await authApi.createUser(payload)
      setNewUserEmail('')
      setNewUserName('')
      setNewUserPassword('')
      setTeamMessage('User created in this tenant.')
      await queryClient.invalidateQueries({ queryKey: ['team-users'] })
    } catch (error) {
      setTeamError(getApiErrorMessage(error))
    }
  }

  async function handleSavePermissions() {
    if (!selectedDocument || !selectedPermissionUser) return
    setTeamMessage(null)
    setTeamError(null)
    const permissions: DocumentPermission[] = (
      documentPermissionsQuery.data ?? []
    ).filter((permission) => permission.user_id !== selectedPermissionUser)
    if (permissionCanRead || permissionCanEdit) {
      permissions.push({
        user_id: selectedPermissionUser,
        can_read: permissionCanRead || permissionCanEdit,
        can_edit: permissionCanEdit,
      })
    }
    try {
      await authApi.setDocumentPermissions(selectedDocument, permissions)
      setTeamMessage('Document access updated.')
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['document-permissions', selectedDocument] }),
        queryClient.invalidateQueries({ queryKey: ['documents'] }),
      ])
      setPermissionDraft(null)
    } catch (error) {
      setTeamError(getApiErrorMessage(error))
    }
  }

  return {
    newUserEmail,
    setNewUserEmail,
    newUserName,
    setNewUserName,
    newUserPassword,
    setNewUserPassword,
    newUserRole,
    setNewUserRole,
    teamMessage,
    teamError,
    selectedDocument,
    setSelectedDocument,
    selectedPermissionUser,
    setSelectedPermissionUser,
    permissionCanRead,
    permissionCanEdit,
    setPermissionCanRead,
    setPermissionCanEdit,
    teamUsersQuery,
    documentPermissionsQuery,
    handleRoleChange,
    handleDeactivateUser,
    handleCreateUser,
    handleSavePermissions,
  }
}

export type TeamAdmin = ReturnType<typeof useTeamAdmin>
