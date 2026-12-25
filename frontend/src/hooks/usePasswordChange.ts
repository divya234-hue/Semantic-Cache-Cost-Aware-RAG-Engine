import { useState } from 'react'
import type { FormEvent } from 'react'
import { authApi, getApiErrorMessage } from '../api'

export function usePasswordChange(onLogout: () => void) {
  const [currentPassword, setCurrentPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [passwordMessage, setPasswordMessage] = useState<string | null>(null)
  const [passwordError, setPasswordError] = useState<string | null>(null)

  async function handleChangePassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setPasswordMessage(null)
    setPasswordError(null)
    try {
      await authApi.changePassword(currentPassword, newPassword)
      setCurrentPassword('')
      setNewPassword('')
      setPasswordMessage('Password changed. Sign in again with your new password.')
      onLogout()
    } catch (error) {
      setPasswordError(getApiErrorMessage(error))
    }
  }

  return {
    currentPassword,
    setCurrentPassword,
    newPassword,
    setNewPassword,
    passwordMessage,
    passwordError,
    handleChangePassword,
  }
}

export type PasswordChange = ReturnType<typeof usePasswordChange>
