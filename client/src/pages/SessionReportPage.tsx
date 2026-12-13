import { useEffect, useState } from 'react'
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom'
import { fetchSessionDetail, getErrorMessage } from '../api/client'
import { ReportContent } from '../components/ReportContent'
import { useAuth } from '../hooks/useAuth'
import { difficulties, type SessionDetail } from '../types/interview'
import { computeSubScores, formatSessionDate } from '../utils/interview'

type ReportLocationState = {
  initialDetail?: SessionDetail
  fromHistory?: boolean
} | null

function SessionReportContent({ sessionId }: { sessionId: string }) {
  const location = useLocation()
  const navigate = useNavigate()
  const { handleUnauthorized } = useAuth()

  const state = location.state as ReportLocationState
  const initialDetail = state?.initialDetail
  const fromHistory = Boolean(state?.fromHistory)
  const hasMatchingInitial = Boolean(
    initialDetail && initialDetail.id === sessionId && initialDetail.report,
  )

  const [detail, setDetail] = useState<SessionDetail | null>(
    hasMatchingInitial && initialDetail ? initialDetail : null,
  )
  const [loading, setLoading] = useState(!hasMatchingInitial)
  const [error, setError] = useState('')

  useEffect(() => {
    if (hasMatchingInitial) return

    let cancelled = false

    async function loadReport() {
      try {
        const fetched = await fetchSessionDetail(sessionId)
        if (cancelled) return
        if (!fetched.finished || !fetched.report) {
          navigate(`/sessions/${fetched.id}`, { replace: true })
          return
        }
        setDetail(fetched)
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

    loadReport()
    return () => {
      cancelled = true
    }
  }, [sessionId, hasMatchingInitial, handleUnauthorized, navigate])

  if (loading) {
    return (
      <div className="history-panel" aria-busy="true">
        <p className="history-status" role="status">Loading this session report…</p>
      </div>
    )
  }

  if (error || !detail || !detail.report) {
    return (
      <div className="history-empty history-error-state">
        <h3>We couldn’t load this report</h3>
        <p>{error || 'This coaching report is not available yet.'}</p>
        <Link className="submit-button" to="/history">
          <span>Back to history</span>
          <span className="button-arrow" aria-hidden="true">↗</span>
        </Link>
      </div>
    )
  }

  const subScores = computeSubScores(detail.evaluations)
  const dateLabel = formatSessionDate(detail.completed_at ?? detail.created_at)
  const difficultyLabel = difficulties.find((item) => item.value === detail.difficulty)?.label ?? detail.difficulty

  return (
    <div className="report-panel">
      {fromHistory && (
        <Link className="text-button history-back" to="/history">
          ← Back to history
        </Link>
      )}
      <div className="report-heading">
        <p className="card-kicker">{fromHistory ? 'PAST SESSION REPORT' : 'YOUR INTERVIEW REPORT'}</p>
        <h2>{fromHistory ? detail.role : (<>A little progress<br />goes a long way.</>)}</h2>
        <p className="card-subtitle">
          {fromHistory ? (
            <>
              {difficultyLabel}
              {' · '}
              {detail.question_count} {detail.question_count === 1 ? 'question' : 'questions'}
              {dateLabel ? ` · ${dateLabel}` : ''}
            </>
          ) : (
            `${detail.role} · ${detail.question_count} ${detail.question_count === 1 ? 'question' : 'questions'}`
          )}
        </p>
      </div>

      <ReportContent
        reportData={detail.report}
        subScores={subScores}
        idPrefix={fromHistory ? 'history' : 'studio'}
        scale={{ minScore: detail.min_score ?? 1, maxScore: detail.max_score ?? 5 }}
      />

      {fromHistory ? (
        <Link className="submit-button history-studio-button" to="/">
          <span>Start a new interview</span>
          <span className="button-arrow" aria-hidden="true">↗</span>
        </Link>
      ) : (
        <Link className="text-button restart-button" to="/">
          Set up another interview <span aria-hidden="true">↗</span>
        </Link>
      )}
    </div>
  )
}

export function SessionReportPage() {
  const { sessionId = '' } = useParams<{ sessionId: string }>()
  return <SessionReportContent key={sessionId} sessionId={sessionId} />
}
