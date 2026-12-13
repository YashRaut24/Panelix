import { lazy, Suspense, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { deleteSessionRequest, fetchSessionsPage, getErrorMessage } from '../api/client'
import { useAuth } from '../hooks/useAuth'
import { difficulties, HISTORY_PAGE_SIZE, type SessionSummary } from '../types/interview'
import { formatSessionDate } from '../utils/interview'

const ProgressChart = lazy(() => (
  import('../components/ProgressChart').then((module) => ({ default: module.ProgressChart }))
))

export function HistoryPage() {
  const { handleUnauthorized } = useAuth()
  const [sessions, setSessions] = useState<SessionSummary[]>([])
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(true)
  const [loadingMore, setLoadingMore] = useState(false)
  const [deletingSessionId, setDeletingSessionId] = useState<string | null>(null)
  const [error, setError] = useState('')
  const [reloadKey, setReloadKey] = useState(0)

  useEffect(() => {
    let cancelled = false

    async function load() {
      try {
        const page = await fetchSessionsPage(HISTORY_PAGE_SIZE, 0)
        if (cancelled) return
        setSessions(page.items)
        setTotal(page.total)
        setError('')
      } catch (requestError: unknown) {
        if (cancelled) return
        if (!handleUnauthorized(requestError)) {
          setError(getErrorMessage(requestError))
        }
      } finally {
        if (!cancelled) {
          setLoading(false)
        }
      }
    }

    load()
    return () => {
      cancelled = true
    }
  }, [handleUnauthorized, reloadKey])

  function handleRetry() {
    setError('')
    setLoading(true)
    setReloadKey((key) => key + 1)
  }

  async function loadMoreHistory() {
    if (loadingMore || sessions.length >= total) return
    setLoadingMore(true)
    setError('')
    try {
      const page = await fetchSessionsPage(HISTORY_PAGE_SIZE, sessions.length)
      setSessions((current) => [...current, ...page.items])
      setTotal(page.total)
    } catch (requestError: unknown) {
      if (!handleUnauthorized(requestError)) {
        setError(getErrorMessage(requestError))
      }
    } finally {
      setLoadingMore(false)
    }
  }

  async function handleDelete(sessionId: string) {
    if (deletingSessionId) return
    setDeletingSessionId(sessionId)
    setError('')
    try {
      await deleteSessionRequest(sessionId)
      setSessions((current) => current.filter((item) => item.id !== sessionId))
      setTotal((current) => Math.max(0, current - 1))
    } catch (requestError: unknown) {
      if (!handleUnauthorized(requestError)) {
        setError(getErrorMessage(requestError))
      }
    } finally {
      setDeletingSessionId(null)
    }
  }

  return (
    <div className="history-panel" aria-busy={loading || loadingMore || undefined}>
      <div className="history-heading">
        <div>
          <p className="card-kicker">YOUR JOURNEY</p>
          <h2>Past sessions</h2>
        </div>
        <Link className="text-button" to="/">
          New interview <span aria-hidden="true">↗</span>
        </Link>
      </div>

      {error && sessions.length > 0 && (
        <p className="error-message" role="alert">{error}</p>
      )}

      {loading ? (
        <p className="history-status" role="status">Loading your sessions…</p>
      ) : error && sessions.length === 0 ? (
        <div className="history-empty history-error-state">
          <h3>We couldn’t load your history</h3>
          <p>{error}</p>
          <button className="submit-button" type="button" onClick={handleRetry}>
            <span>Try again</span>
            <span className="button-arrow" aria-hidden="true">↻</span>
          </button>
        </div>
      ) : sessions.length === 0 ? (
        <div className="history-empty">
          <span className="history-empty-icon" aria-hidden="true">↗</span>
          <h3>No sessions yet</h3>
          <p>Your completed interviews will be kept here with their scores.</p>
          <Link className="submit-button" to="/">
            <span>Start your first interview</span>
            <span className="button-arrow" aria-hidden="true">↗</span>
          </Link>
        </div>
      ) : (
        <>
          <Suspense fallback={<p className="history-status" role="status">Loading progress chart…</p>}>
            <ProgressChart sessions={sessions} />
          </Suspense>
          <div className="history-list">
            {sessions.map((summary) => {
              const target = summary.finished
                ? `/sessions/${summary.id}/report`
                : `/sessions/${summary.id}`
              return (
                <div className="history-row" key={summary.id}>
                  <Link
                    className="history-card"
                    to={target}
                    state={summary.finished ? { fromHistory: true } : undefined}
                  >
                    <div className="history-card-copy">
                      <span className="history-card-role">{summary.role}</span>
                      <span className="history-card-meta">
                        {difficulties.find((item) => item.value === summary.difficulty)?.label ?? summary.difficulty}
                        {' · '}
                        {summary.question_count}/{summary.max_questions} questions
                        {formatSessionDate(summary.completed_at ?? summary.created_at)
                          ? ` · ${formatSessionDate(summary.completed_at ?? summary.created_at)}`
                          : ''}
                      </span>
                    </div>
                    {summary.finished ? (
                      <div className="history-card-score">
                        <strong>{summary.overall_score ?? '—'}</strong>
                        <span>/ {summary.max_score ?? 5}</span>
                      </div>
                    ) : (
                      <span className="history-card-status">Resume</span>
                    )}
                    <span className="history-card-arrow" aria-hidden="true">›</span>
                  </Link>
                  <button
                    className="history-delete-button"
                    type="button"
                    aria-label={`Delete ${summary.role} session`}
                    title="Delete session"
                    disabled={deletingSessionId === summary.id}
                    onClick={() => handleDelete(summary.id)}
                  >
                    {deletingSessionId === summary.id ? '…' : '×'}
                  </button>
                </div>
              )
            })}
          </div>
          {sessions.length < total && (
            <button
              className="secondary-button history-load-more"
              type="button"
              disabled={loadingMore}
              onClick={loadMoreHistory}
            >
              {loadingMore ? 'Loading more…' : `Load more (${total - sessions.length} remaining)`}
            </button>
          )}
        </>
      )}
    </div>
  )
}
