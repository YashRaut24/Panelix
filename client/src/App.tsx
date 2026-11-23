import axios from 'axios'
import { useState, type FormEvent } from 'react'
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
  transcript: { role: string; content: string }[]
}

function getErrorMessage(error: unknown): string {
  if (axios.isAxiosError<{ detail?: string }>(error)) {
    return error.response?.data.detail ?? 'Could not start your interview. Please try again.'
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
    } catch (requestError: unknown) {
      setError(getErrorMessage(requestError))
    } finally {
      setLoading(false)
    }
  }

  const selectedDifficulty = difficulties.find((option) => option.value === difficulty)
  const firstQuestion = session?.transcript.find((message) => message.role === 'interviewer')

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
            <div className="step-item active"><span className="step-number">01</span><span>Set your direction</span></div>
            <span className="step-connector" aria-hidden="true" />
            <div className="step-item"><span className="step-number">02</span><span>Find your rhythm</span></div>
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
          {session && firstQuestion ? (
            <div className="started-state" role="status">
              <span className="success-icon" aria-hidden="true">✓</span>
              <p className="card-kicker">YOU’RE ALL SET</p>
              <h2>Your interview<br />starts here.</h2>
              <p className="question-label">YOUR FIRST QUESTION</p>
              <blockquote>{firstQuestion.content}</blockquote>
              <dl className="session-summary">
                <div><dt>Role</dt><dd>{session.role}</dd></div>
                <div><dt>Level</dt><dd>{selectedDifficulty?.label ?? session.difficulty}</dd></div>
                <div><dt>Questions</dt><dd>{session.max_questions}</dd></div>
                <div><dt>Focus</dt><dd>{session.focus}</dd></div>
              </dl>
              <button
                className="text-button"
                type="button"
                onClick={() => setSession(null)}
              >
                Set up another interview <span aria-hidden="true">↗</span>
              </button>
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
