import { createContext } from 'react'
import type { UserAccount } from '../types/interview'

export type AuthContextValue = {
  user: UserAccount | null
  authChecking: boolean
  sessionNotice: string
  clearSessionNotice: () => void
  authenticate: (
    mode: 'login' | 'register',
    payload: { name?: string; email: string; password: string },
  ) => Promise<UserAccount>
  logout: () => Promise<void>
  handleUnauthorized: (error: unknown) => boolean
}

export const AuthContext = createContext<AuthContextValue | null>(null)
