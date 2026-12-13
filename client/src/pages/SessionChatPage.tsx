import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom'
import {
  fetchSessionDetail,
  finishSessionRequest,
  getErrorMessage,
  streamAnswerSubmission,
} from '../api/client'
import { useAuth } from '../hooks/useAuth'
import { useQuestionTimer } from '../hooks/useQuestionTimer'
import {
  difficulties,
  MAX_ANSWER_LENGTH,
  type ChatMessage,
  type Session,
  type SessionDetail,
} from '../types/interview'
import { hydrateSessionMessages } from '../utils/interview'

type ChatLocationState = {
  initialSession?: Session
} | null

function SessionChatContent({ sessionId }: { sessionId: string }) {
  const location = useLocation()
  const navigate = useNavigate()
  const { handleUnauthorized } = useAuth()

  const initialSession = (location.state as ChatLocationState)?.initialSession
  const hasMatchingInitial = Boolean(initialSession && initialSession.id === sessionId)

  const [session, setSession] = useState<Session | null>(
    hasMatchingInitial && initialSession ? initialSession : null,
  )
  const [messages, setMessages] = useState<ChatMessage[]>(
    hasMatchingInitial && initialSession ? initialSession.transcript : [],
  )
  const [answeredCount, setAnsweredCount] = useState(
    hasMatchingInitial && initialSession ? initialSession.question_count : 0,
  )
  const [complete, setComplete] = useState(
    hasMatchingInitial && initialSession
      ? initialSession.question_count >= initialSession.max_questions
      : false,
  )
  const [answer, setAnswer] = useState('')
  const [streamingQuestion, setStreamingQuestion] = useState<string | null>(null)
  const [sessionLoading, setSessionLoading] = useState(!hasMatchingInitial)
  const [loadError, setLoadError] = useState('')
  const [loading, setLoading] = useState(false)
  const [reportLoading, setReportLoading] = useState(false)
  const [error, setError] = useState('')
  const chatEndRef = useRef<HTMLDivElement>(null)

  const currentQuestion = messages.filter((message) => message.role === 'interviewer').length
  const currentInterviewerMessage = [...messages].reverse().find(
    (message) => message.role === 'interviewer',
  )
  const timerActive = Boolean(
    session && !complete && !loading && !reportLoading && !sessionLoading && currentQuestion > 0,
  )
  const {
    formattedTime,
    startTimer,
    pauseTimer,
    resumeTimer,
    resetTimer,
  } = useQuestionTimer(timerActive)

  useEffect(() => {
    if (hasMatchingInitial) return

    let cancelled = false

    async function loadSession() {
      try {
        const detail = await fetchSessionDetail(sessionId)
        if (cancelled) return
        if (detail.finished && detail.report) {
          navigate(`/sessions/${detail.id}/report`, {
            replace: true,
            state: { initialDetail: detail },
          })
          return
        }
        const isComplete = detail.finished || detail.question_count >= detail.max_questions
        setSession(detail)
        setMessages(hydrateSessionMessages(detail))
        setAnsweredCount(detail.question_count)
        setComplete(isComplete)
        setAnswer('')
        if (isComplete) {
          resetTimer()
        } else {
          startTimer()
        }
      } catch (requestError: unknown) {
        if (cancelled) return
        if (!handleUnauthorized(requestError)) {
          setLoadError(getErrorMessage(requestError))
        }
      } finally {
        if (!cancelled) {
          setSessionLoading(false)
        }
      }
    }

    loadSession()
    return () => {
      cancelled = true
    }
  }, [sessionId, hasMatchingInitial, handleUnauthorized, navigate, startTimer, resetTimer])

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [messages, loading, streamingQuestion])

  async function handleAnswerSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!session || !answer.trim() || loading || reportLoading || complete) return

    const trimmedAnswer = answer.trim()
    pauseTimer()
    setLoading(true)
    setError('')
    setStreamingQuestion(null)

    let candidateInserted = false
    let finished = false

    const upsertCandidateEvaluation = (evaluation: NonNullable<ChatMessage['evaluation']>) => {
      const candidateMessage: ChatMessage = {
        role: 'candidate',
        content: trimmedAnswer,
        evaluation,
      }
      if (!candidateInserted) {
        candidateInserted = true
        setMessages((currentMessages) => [...currentMessages, candidateMessage])
      } else {
        setMessages((currentMessages) => [
          ...currentMessages.slice(0, -1),
          candidateMessage,
        ])
      }
    }

    try {
      await streamAnswerSubmission(session.id, answer, {
        onEvaluation: (evaluation) => {
          upsertCandidateEvaluation(evaluation)
          setAnswer('')
        },
        onQuestionDelta: (delta) => {
          setStreamingQuestion((prev) => (prev ?? '') + delta)
        },
        onDone: (donePayload) => {
          upsertCandidateEvaluation(donePayload)
          if (donePayload.next_question) {
            setMessages((currentMessages) => [
              ...currentMessages,
              { role: 'interviewer', content: donePayload.next_question as string },
            ])
          }
          setStreamingQuestion(null)
          setAnsweredCount((count) => count + 1)
          setComplete(donePayload.report_ready)
          setAnswer('')
          if (donePayload.next_question) {
            startTimer()
          }
          finished = true
        },
      })
    } catch (requestError: unknown) {
      if (handleUnauthorized(requestError)) {
        return
      }
      if (candidateInserted && !finished) {
        setMessages((currentMessages) => currentMessages.slice(0, -1))
        setAnswer(trimmedAnswer)
      }
      setStreamingQuestion(null)
      resumeTimer()
      setError(getErrorMessage(requestError))
    } finally {
      setLoading(false)
    }
  }

  async function handleFinishInterview() {
    if (!session || loading || reportLoading || answeredCount < 1) return

    pauseTimer()
    setReportLoading(true)
    setError('')
    try {
      const data = await finishSessionRequest(session.id)
      resetTimer()
      const completedDetail: SessionDetail = {
        ...session,
        rubric_name: '',
        finished: true,
        question_count: answeredCount,
        transcript: messages,
        report: data.report,
        evaluations: messages.flatMap((message) => (
          message.evaluation
            ? [{
                technical_evaluation: message.evaluation.technical_evaluation,
                hr_evaluation: message.evaluation.hr_evaluation,
                follow_up: message.evaluation.follow_up,
                difficulty_raised: message.evaluation.difficulty_raised,
              }]
            : []
        )),
      }
      navigate(`/sessions/${session.id}/report`, {
        replace: true,
        state: { initialDetail: completedDetail },
      })
    } catch (requestError: unknown) {
      if (!handleUnauthorized(requestError)) {
        if (!complete) {
          resumeTimer()
        }
        setError(getErrorMessage(requestError))
      }
    } finally {
      setReportLoading(false)
    }
  }

  if (sessionLoading) {
    return (
      <div className="history-panel" aria-busy="true">
        <p className="history-status" role="status">Loading your interview…</p>
      </div>
    )
  }

  if (loadError || !session) {
    return (
      <div className="history-empty history-error-state">
        <h3>We couldn’t open this interview</h3>
        <p>{loadError || 'This interview session could not be found.'}</p>
        <Link className="submit-button" to="/">
          <span>Set up a new interview</span>
          <span className="button-arrow" aria-hidden="true">↗</span>
        </Link>
      </div>
    )
  }

  const selectedDifficulty = difficulties.find((option) => option.value === session.difficulty)
  const sessionMaxScore = session.max_score ?? 5

  return (
    <div className="chat-panel" aria-busy={loading || reportLoading || undefined}>
      <div className="chat-heading">
        <div>
          <p className="card-kicker">{complete ? 'INTERVIEW COMPLETE' : 'YOUR INTERVIEW'}</p>
          <h2>{complete ? 'That’s a wrap.' : 'Find your rhythm.'}</h2>
          <p className="card-subtitle">{session.role} · {selectedDifficulty?.label ?? session.difficulty}</p>
        </div>
        {!complete && (
          <div className="chat-meta">
            <span className="question-timer" aria-label={`Time on this question: ${formattedTime}`}>
              <span className="timer-icon" aria-hidden="true">◷</span>
              <span aria-hidden="true">{formattedTime}</span>
            </span>
            <span className="question-progress">
              Question {Math.min(currentQuestion, session.max_questions)} of {session.max_questions}
            </span>
          </div>
        )}
      </div>

      <div className="chat-transcript" role="log" aria-label="Interview conversation" aria-live="polite">
        {messages.map((message, index) => (
          <div className={`chat-message ${message.role}`} key={`${message.role}-${index}`}>
            <span className="message-author">
              {message.role === 'interviewer' ? 'Terravyn' : 'You'}
            </span>
            <p className="message-bubble">{message.content}</p>
            {message.evaluation && (
              <details className="answer-feedback">
                <summary>
                  Feedback · Technical {message.evaluation.technical_evaluation.score}/{sessionMaxScore}
                </summary>
                <div className="feedback-content">
                  <p>{message.evaluation.hr_evaluation.feedback}</p>
                  {message.evaluation.technical_evaluation.missed_points.length > 0 && (
                    <>
                      <strong>Points to explore</strong>
                      <ul>
                        {message.evaluation.technical_evaluation.missed_points.map((point, pointIndex) => (
                          <li key={`${pointIndex}-${point}`}>{point}</li>
                        ))}
                      </ul>
                    </>
                  )}
                  <strong>One possible answer</strong>
                  <p>{message.evaluation.technical_evaluation.ideal_answer}</p>
                </div>
              </details>
            )}
          </div>
        ))}
        {loading && (
          streamingQuestion ? (
            <div className="chat-message interviewer" role="status" aria-label="Interviewer is responding">
              <span className="message-author">Terravyn</span>
              <p className="message-bubble">
                {streamingQuestion}
                <span className="streaming-cursor" aria-hidden="true" />
              </p>
            </div>
          ) : (
            <div className="chat-message interviewer typing-message" role="status" aria-label="Interviewer is thinking">
              <span className="message-author">Terravyn</span>
              <span className="typing-indicator" aria-hidden="true">
                <span /><span /><span />
              </span>
            </div>
          )
        )}
        {complete && (
          <p className="chat-complete-note" role="status">
            You answered {answeredCount} {answeredCount === 1 ? 'question' : 'questions'}. Your interview report is ready.
          </p>
        )}
        <div ref={chatEndRef} />
      </div>

      {error && <p className="error-message chat-error" role="alert">{error}</p>}

      {complete ? (
        <button
          className="submit-button report-button"
          type="button"
          onClick={handleFinishInterview}
          disabled={reportLoading}
        >
          <span>{reportLoading ? 'Creating your report…' : 'View your report'}</span>
          {!reportLoading && <span className="button-arrow" aria-hidden="true">↗</span>}
        </button>
      ) : (
        <form className="answer-form" onSubmit={handleAnswerSubmit}>
          <label className="field-label" htmlFor="answer">
            {currentInterviewerMessage ? 'Your answer' : 'Preparing your first question…'}
          </label>
          <textarea
            id="answer"
            value={answer}
            onChange={(event) => setAnswer(event.target.value)}
            onKeyDown={(event) => {
              if (
                event.key === 'Enter'
                && !event.shiftKey
                && !event.nativeEvent.isComposing
                && event.keyCode !== 229
              ) {
                event.preventDefault()
                event.currentTarget.form?.requestSubmit()
              }
            }}
            placeholder="Take a moment to think, then write your answer…"
            rows={3}
            maxLength={MAX_ANSWER_LENGTH}
            autoFocus
            disabled={loading || reportLoading || !currentInterviewerMessage}
            required
          />
          <div className="answer-form-footer">
            <span>
              Enter to send · Shift + Enter for a new line
              {answer.length >= 3000 ? ` · ${answer.length}/${MAX_ANSWER_LENGTH} chars` : ''}
            </span>
            <div className="answer-form-actions">
              {answeredCount >= 1 ? (
                <button
                  className="secondary-button"
                  type="button"
                  onClick={handleFinishInterview}
                  disabled={loading || reportLoading}
                >
                  {reportLoading ? 'Creating report…' : 'End & get report'}
                </button>
              ) : (
                <Link className="text-button exit-button" to="/">
                  Exit interview
                </Link>
              )}
              <button
                className="submit-button send-button"
                type="submit"
                disabled={loading || reportLoading || !answer.trim()}
              >
                <span>{loading ? 'Thinking…' : 'Send answer'}</span>
                {!loading && <span className="button-arrow" aria-hidden="true">↗</span>}
              </button>
            </div>
          </div>
        </form>
      )}
    </div>
  )
}

export function SessionChatPage() {
  const { sessionId = '' } = useParams<{ sessionId: string }>()
  return <SessionChatContent key={sessionId} sessionId={sessionId} />
}
