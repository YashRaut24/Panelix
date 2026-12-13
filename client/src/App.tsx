import type { ReactNode } from 'react'
import { Navigate, Route, Routes, useLocation } from 'react-router-dom'
import './App.css'
import { AppLayout } from './components/AppLayout'
import { AuthProvider } from './context/AuthContext'
import { useAuth } from './hooks/useAuth'
import { AuthPage } from './pages/AuthPage'
import { HistoryPage } from './pages/HistoryPage'
import { SessionChatPage } from './pages/SessionChatPage'
import { SessionReportPage } from './pages/SessionReportPage'
import { SetupPage } from './pages/SetupPage'

function AuthCheckingFallback() {
  return (
    <div className="history-panel">
      <p className="history-status" role="status">Checking your session…</p>
    </div>
  )
}

function RequireAuth({ children }: { children: ReactNode }) {
  const { user, authChecking } = useAuth()
  const location = useLocation()

  if (authChecking) {
    return <AuthCheckingFallback />
  }
  if (!user) {
    const from = `${location.pathname}${location.search}`
    return <Navigate to="/login" replace state={{ from }} />
  }
  return <>{children}</>
}

function GuestOnly({ children }: { children: ReactNode }) {
  const { user, authChecking } = useAuth()
  const location = useLocation()

  if (authChecking) {
    return <AuthCheckingFallback />
  }
  if (user) {
    const from = (location.state as { from?: string } | null)?.from
    const target = from && from !== '/login' && from !== '/register' ? from : '/'
    return <Navigate to={target} replace />
  }
  return <>{children}</>
}

function App() {
  return (
    <AuthProvider>
      <Routes>
        <Route element={<AppLayout />}>
          <Route
            path="/login"
            element={(
              <GuestOnly>
                <AuthPage mode="login" />
              </GuestOnly>
            )}
          />
          <Route
            path="/register"
            element={(
              <GuestOnly>
                <AuthPage mode="register" />
              </GuestOnly>
            )}
          />
          <Route
            path="/"
            element={(
              <RequireAuth>
                <SetupPage />
              </RequireAuth>
            )}
          />
          <Route
            path="/history"
            element={(
              <RequireAuth>
                <HistoryPage />
              </RequireAuth>
            )}
          />
          <Route
            path="/sessions/:sessionId"
            element={(
              <RequireAuth>
                <SessionChatPage />
              </RequireAuth>
            )}
          />
          <Route
            path="/sessions/:sessionId/report"
            element={(
              <RequireAuth>
                <SessionReportPage />
              </RequireAuth>
            )}
          />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </AuthProvider>
  )
}

export default App
