import { Suspense, useEffect } from 'react'
import { Link, Outlet, useLocation, useMatch, useNavigate } from 'react-router-dom'
import { useAuth } from '../hooks/useAuth'

function getPageTitle(pathname: string): string {
  if (pathname === '/login') return 'Sign in | Terravyn'
  if (pathname === '/register') return 'Create account | Terravyn'
  if (pathname === '/history') return 'Session history | Terravyn'
  if (/^\/sessions\/[^/]+\/report$/.test(pathname)) return 'Interview report | Terravyn'
  if (/^\/sessions\/[^/]+$/.test(pathname)) return 'Interview session | Terravyn'
  return 'Set up your interview | Terravyn'
}

export function AppLayout() {
  const { user, authChecking, logout } = useAuth()
  const location = useLocation()
  const navigate = useNavigate()
  const isHistoryRoute = Boolean(useMatch('/history'))
  const isChatRoute = Boolean(useMatch('/sessions/:sessionId'))
  const isReportRoute = Boolean(useMatch('/sessions/:sessionId/report'))
  const isStep1Active = !isChatRoute && !isReportRoute
  const isStep2Active = isChatRoute && !isReportRoute
  const isStep3Active = isReportRoute

  useEffect(() => {
    document.title = getPageTitle(location.pathname)
  }, [location.pathname])

  async function handleSignOut() {
    await logout()
    navigate('/login', { replace: true })
  }

  return (
    <main className="page-shell">
      <header className="topbar">
        <Link
          className="wordmark wordmark-button"
          to="/"
          aria-label="Terravyn home"
        >
          <span className="wordmark-icon" aria-hidden="true">T</span>
          terravyn
        </Link>
        <div className="topbar-actions">
          {user && !isHistoryRoute && (
            <Link className="history-link" to="/history">
              History
            </Link>
          )}
          {user && (
            <>
              <span className="topbar-user" title={user.email}>{user.name}</span>
              <button className="history-link" type="button" onClick={handleSignOut}>
                Sign out
              </button>
            </>
          )}
          <span className="topbar-note"><span className="status-dot" /> Interview studio</span>
        </div>
      </header>

      <section className="setup-layout" aria-labelledby="page-title">
        <div className="intro">
          <div className="eyebrow"><span className="eyebrow-line" /> YOUR NEXT CHAPTER</div>
          <h1 id="page-title">Make room for<br /><em>your potential.</em></h1>
          <p className="intro-copy">
            A thoughtful interview is a conversation, not a test. Set the direction
            and we’ll take it one question at a time.
          </p>
          <div className="step-list" aria-label="Interview steps">
            <div
              className={`step-item${isStep1Active ? ' active' : ''}`}
              aria-current={isStep1Active ? 'step' : undefined}
            >
              <span className="step-number">01</span>
              <span>Set your direction</span>
            </div>
            <span className="step-connector" aria-hidden="true" />
            <div
              className={`step-item${isStep2Active ? ' active' : ''}`}
              aria-current={isStep2Active ? 'step' : undefined}
            >
              <span className="step-number">02</span>
              <span>Find your rhythm</span>
            </div>
            <span className="step-connector" aria-hidden="true" />
            <div
              className={`step-item${isStep3Active ? ' active' : ''}`}
              aria-current={isStep3Active ? 'step' : undefined}
            >
              <span className="step-number">03</span>
              <span>Grow with insight</span>
            </div>
          </div>
          <div className="quote-card">
            <span className="quote-mark" aria-hidden="true">“</span>
            <p>Every great answer starts with the space to think.</p>
            <span className="quote-caption">A little room goes a long way</span>
          </div>
        </div>

        <div className="form-card" aria-busy={authChecking || undefined}>
          <Suspense
            fallback={(
              <div className="history-panel" aria-busy="true">
                <p className="history-status" role="status">Loading…</p>
              </div>
            )}
          >
            <Outlet />
          </Suspense>
        </div>
      </section>

      <footer className="page-footer">
        <span>© 2026 Terravyn</span>
        <span>Thoughtful practice. Meaningful progress.</span>
      </footer>
    </main>
  )
}
