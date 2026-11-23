import axios from 'axios'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import './App.css'

const focusOptions = [
  'Balanced interview',
  'Programming fundamentals',
  'API and HTTP fundamentals',
  'Data modeling and databases',
  'Problem solving and debugging',
  'Testing and code quality',
  'Security and reliability basics',
  'Communication and learning',
]

const difficulties = [
  { value: 'easy', label: 'Beginner', description: 'Build confidence with the basics' },
  { value: 'medium', label: 'Intermediate', description: 'Explore practical scenarios' },
  { value: 'hard', label: 'Advanced', description: 'Dig into complex trade-offs' },
] as const

type Difficulty = (typeof difficulties)[number]['value']

type Session = {
  id: string
  role: string
  focus: string
  difficulty: Difficulty
  max_questions: number
  question_count: number
  transcript: ChatMessage[]
}

type AnswerEvaluation = {
  technical_evaluation: {
    score: number
    missed_points: string[]
    ideal_answer: string
  }
  hr_evaluation: {
    structure_score: number
    clarity_score: number
    confidence_score: number
    feedback: string
  }
  next_question: string | null
  report_ready: boolean
  follow_up: boolean
  difficulty_raised: boolean
}

type ChatMessage = {
  role: 'interviewer' | 'candidate'
  content: string
  evaluation?: AnswerEvaluation
}

function getErrorMessage(error: unknown): string {
  if (axios.isAxiosError<{ detail?: string }>(error)) {
    return error.response?.data.detail ?? 'Your request could not be completed. Please try again.'
  }
  return 'Something went wrong. Please try again.'
}

function App() {
  const [role, setRole] = useState('Backend Intern')
  const [difficulty, setDifficulty] = useState<Difficulty>('medium')
  const [questionCount, setQuestionCount] = useState(10)
  const [focus, setFocus] = useState(focusOptions[0])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [session, setSession] = useState<Session | null>(null)
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [answer, setAnswer] = useState('')
  const [answeredCount, setAnsweredCount] = useState(0)
  const [complete, setComplete] = useState(false)
  const chatEndRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [messages, loading])

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setLoading(true)
    setError('')
    setSession(null)

    try {
      const response = await axios.post<Session>('/api/sessions', {
        role,
        difficulty,
        max_questions: questionCount,
        focus,
      })
      setSession(response.data)
      setMessages(response.data.transcript)
      setAnsweredCount(response.data.question_count)
      setComplete(false)
      setAnswer('')
    } catch (requestError: unknown) {
      setError(getErrorMessage(requestError))
    } finally {
      setLoading(false)
    }
  }

  async function handleAnswerSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!session || !answer.trim() || loading || complete) return

    setLoading(true)
    setError('')
    try {
      const response = await axios.post<AnswerEvaluation>(
        `/api/sessions/${session.id}/answer`,
        { answer },
      )
      const candidateMessage: ChatMessage = {
        role: 'candidate',
        content: answer.trim(),
        evaluation: response.data,
      }
      setMessages((currentMessages) => [
        ...currentMessages,
        candidateMessage,
        ...(response.data.next_question
          ? [{ role: 'interviewer' as const, content: response.data.next_question }]
          : []),
      ])
      setAnsweredCount((count) => count + 1)
      setComplete(response.data.report_ready)
      setAnswer('')
    } catch (requestError: unknown) {
      setError(getErrorMessage(requestError))
    } finally {
      setLoading(false)
    }
  }

  function resetInterview() {
    setSession(null)
    setMessages([])
    setAnswer('')
    setAnsweredCount(0)
    setComplete(false)
    setError('')
  }

  const selectedDifficulty = difficulties.find((option) => option.value === difficulty)
  const currentQuestion = messages.filter((message) => message.role === 'interviewer').length
  const currentInterviewerMessage = [...messages].reverse().find((message) => message.role === 'interviewer')

  return (
    <main className="page-shell">
      <header className="topbar">
        <a className="wordmark" href="/" aria-label="Terravyn home">
          <span className="wordmark-icon" aria-hidden="true">T</span>
          terravyn
        </a>
        <span className="topbar-note"><span className="status-dot" /> Interview studio</span>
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
            <div className={`step-item${session ? '' : ' active'}`}><span className="step-number">01</span><span>Set your direction</span></div>
            <span className="step-connector" aria-hidden="true" />
            <div className={`step-item${session ? ' active' : ''}`}><span className="step-number">02</span><span>Find your rhythm</span></div>
            <span className="step-connector" aria-hidden="true" />
            <div className="step-item"><span className="step-number">03</span><span>Grow with insight</span></div>
          </div>
          <div className="quote-card">
            <span className="quote-mark" aria-hidden="true">“</span>
            <p>Every great answer starts with the space to think.</p>
            <span className="quote-caption">A little room goes a long way</span>
          </div>
        </div>

        <div className="form-card">
          {session ? (
            <div className="chat-panel">
              <div className="chat-heading">
                <div>
                  <p className="card-kicker">{complete ? 'INTERVIEW COMPLETE' : 'YOUR INTERVIEW'}</p>
                  <h2>{complete ? 'That’s a wrap.' : 'Find your rhythm.'}</h2>
                  <p className="card-subtitle">{session.role} · {selectedDifficulty?.label ?? session.difficulty}</p>
                </div>
                {!complete && (
                  <span className="question-progress">
                    Question {Math.min(currentQuestion, session.max_questions)} of {session.max_questions}
                  </span>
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
                          Feedback · Technical {message.evaluation.technical_evaluation.score}/5
                        </summary>
                        <div className="feedback-content">
                          <p>{message.evaluation.hr_evaluation.feedback}</p>
                          {message.evaluation.technical_evaluation.missed_points.length > 0 && (
                            <>
                              <strong>Points to explore</strong>
                              <ul>
                                {message.evaluation.technical_evaluation.missed_points.map((point) => (
                                  <li key={point}>{point}</li>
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
                  <div className="chat-message interviewer typing-message" role="status" aria-label="Interviewer is thinking">
                    <span className="message-author">Terravyn</span>
                    <span className="typing-indicator" aria-hidden="true">
                      <span /><span /><span />
                    </span>
                  </div>
                )}
                {complete && (
                  <p className="chat-complete-note" role="status">
                    You answered {answeredCount} {answeredCount === 1 ? 'question' : 'questions'}. Your interview report is ready to be generated.
                  </p>
                )}
                <div ref={chatEndRef} />
              </div>

              {error && <p className="error-message chat-error" role="alert">{error}</p>}

              {complete ? (
                <button className="text-button restart-button" type="button" onClick={resetInterview}>
                  Set up another interview <span aria-hidden="true">↗</span>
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
                      if (event.key === 'Enter' && !event.shiftKey) {
                        event.preventDefault()
                        event.currentTarget.form?.requestSubmit()
                      }
                    }}
                    placeholder="Take a moment to think, then write your answer…"
                    rows={3}
                    autoFocus
                    disabled={loading || !currentInterviewerMessage}
                    required
                  />
                  <div className="answer-form-footer">
                    <span>Enter to send · Shift + Enter for a new line</span>
                    <button className="submit-button send-button" type="submit" disabled={loading || !answer.trim()}>
                      <span>{loading ? 'Thinking…' : 'Send answer'}</span>
                      {!loading && <span className="button-arrow" aria-hidden="true">↗</span>}
                    </button>
                  </div>
                </form>
              )}
            </div>
          ) : (
            <>
              <div className="card-heading">
                <p className="card-kicker">A MOMENT FOR YOU</p>
                <h2 id="form-heading">Set your scene</h2>
                <p className="card-subtitle">A few details help us make this interview yours.</p>
              </div>

              <form className="setup-form" onSubmit={handleSubmit} aria-labelledby="form-heading">
                <label className="field-label" htmlFor="role">The role you’re exploring</label>
                <div className="input-wrap role-wrap">
                  <span className="input-icon" aria-hidden="true">↗</span>
                  <input
                    id="role"
                    name="role"
                    type="text"
                    value={role}
                    onChange={(event) => setRole(event.target.value)}
                    placeholder="e.g. Backend intern"
                    minLength={1}
                    maxLength={120}
                    required
                  />
                </div>

                <fieldset className="field-group">
                  <legend className="field-label">Where are you in your journey?</legend>
                  <div className="level-options">
                    {difficulties.map((option) => (
                      <button
                        className={`level-option${difficulty === option.value ? ' selected' : ''}`}
                        key={option.value}
                        type="button"
                        aria-pressed={difficulty === option.value}
                        onClick={() => setDifficulty(option.value)}
                      >
                        <span className="level-radio" aria-hidden="true" />
                        <span className="level-copy">
                          <span className="level-name">{option.label}</span>
                          <span className="level-description">{option.description}</span>
                        </span>
                      </button>
                    ))}
                  </div>
                </fieldset>

                <div className="field-row">
                  <div className="field-group question-field">
                    <label className="field-label" htmlFor="question-count">How many questions?</label>
                    <div className="input-wrap number-wrap">
                      <input
                        id="question-count"
                        name="question-count"
                        type="number"
                        min={1}
                        max={50}
                        value={questionCount}
                        onChange={(event) => setQuestionCount(Number(event.target.value))}
                        required
                      />
                      <span className="input-suffix">questions</span>
                    </div>
                  </div>
                  <p className="field-hint">Take it at your own pace.<br />You can always stop early.</p>
                </div>

                <div className="field-group">
                  <label className="field-label" htmlFor="focus">What would you like to focus on?</label>
                  <div className="input-wrap select-wrap">
                    <select
                      id="focus"
                      name="focus"
                      value={focus}
                      onChange={(event) => setFocus(event.target.value)}
                    >
                      {focusOptions.map((option) => (
                        <option key={option} value={option}>{option}</option>
                      ))}
                    </select>
                    <span className="select-chevron" aria-hidden="true">⌄</span>
                  </div>
                  <p className="focus-hint">Choose a topic or let the conversation find its own path.</p>
                </div>

                {error && <p className="error-message" role="alert">{error}</p>}

                <button className="submit-button" type="submit" disabled={loading || !role.trim() || questionCount < 1 || questionCount > 50}>
                  <span>{loading ? 'Preparing your interview…' : 'Begin your interview'}</span>
                  {!loading && <span className="button-arrow" aria-hidden="true">↗</span>}
                </button>
                <p className="privacy-note"><span aria-hidden="true">✳</span> Your practice, your pace. No pressure, just progress.</p>
              </form>
            </>
          )}
        </div>
      </section>

      <footer className="page-footer">
        <span>© 2026 Terravyn</span>
        <span>Thoughtful practice. Meaningful progress.</span>
      </footer>
    </main>
  )
}

export default App
