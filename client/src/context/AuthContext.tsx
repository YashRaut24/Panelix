import { useCallback, useEffect, useState, type ReactNode } from 'react'
import {
  fetchCurrentUser,
  isUnauthorizedError,
  logoutRequest,
  setAuthToken,
  submitAuthRequest,
  UnauthorizedRequestError,
} from '../api/client'
import type { UserAccount } from '../types/interview'
import { AuthContext } from './authContextValue'

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<UserAccount | null>(null)
  const [authChecking, setAuthChecking] = useState(true)
  const [sessionNotice, setSessionNotice] = useState('')

  useEffect(() => {
    let cancelled = false

    async function loadUser() {
      try {
        const currentUser = await fetchCurrentUser()
        if (!cancelled) {
          setUser(currentUser)
        }
      } catch {
        if (!cancelled) {
          setUser(null)
        }
      } finally {
        if (!cancelled) {
          setAuthChecking(false)
        }
      }
    }

    loadUser()
    return () => {
      cancelled = true
    }
  }, [])

  const clearSessionNotice = useCallback(() => {
    setSessionNotice('')
  }, [])

  const authenticate = useCallback(async (
    mode: 'login' | 'register',
    payload: { name?: string; email: string; password: string },
  ) => {
    const data = await submitAuthRequest(mode, payload)
    if (data.access_token) {
      setAuthToken(data.access_token)
    }
    setSessionNotice('')
    setUser(data.user)
    return data.user
  }, [])

  const logout = useCallback(async () => {
    try {
      await logoutRequest()
    } catch {
      // Clear local user state even if logout request fails.
    }
    setAuthToken(null)
    setSessionNotice('')
    setUser(null)
  }, [])

  const handleUnauthorized = useCallback((error: unknown): boolean => {
    if (error instanceof UnauthorizedRequestError || isUnauthorizedError(error)) {
      setAuthToken(null)
      setUser(null)
      setSessionNotice('Your session expired. Please sign in again.')
      return true
    }
    return false
  }, [])

  return (
    <AuthContext.Provider
      value={{
        user,
        authChecking,
        sessionNotice,
        clearSessionNotice,
        authenticate,
        logout,
        handleUnauthorized,
      }}
    >
      {children}
    </AuthContext.Provider>
  )
}
