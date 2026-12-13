import { useMemo, useState, type FormEvent } from 'react'
import { Navigate, useNavigate, useSearchParams } from 'react-router-dom'
import { createSessionRequest, getErrorMessage } from '../api/client'
import { useAuth } from '../hooks/useAuth'
import { useRubrics } from '../hooks/useRubrics'
import { BALANCED_FOCUS, difficulties, type Difficulty } from '../types/interview'
import { getFocusOptionsForRubric, inferRubricId } from '../utils/interview'

export function SetupPage() {
  const { handleUnauthorized } = useAuth()
  const rubrics = useRubrics()
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()

  const [role, setRole] = useState('Backend Intern')
  const [rubricName, setRubricName] = useState('backend_intern')
  const [difficulty, setDifficulty] = useState<Difficulty>('medium')
  const [questionCount, setQuestionCount] = useState(10)
  const [focus, setFocus] = useState(BALANCED_FOCUS)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  const legacySessionId = searchParams.get('session')
  const activeRubric = rubrics.find((item) => item.id === rubricName) ?? rubrics[0]
  const focusOptions = useMemo(
    () => getFocusOptionsForRubric(activeRubric),
    [activeRubric],
  )
  const selectedFocus = focusOptions.includes(focus) ? focus : BALANCED_FOCUS

  if (legacySessionId) {
    return <Navigate to={`/sessions/${encodeURIComponent(legacySessionId)}`} replace />
  }

  function handleRubricChange(nextRubricId: string) {
    setRubricName(nextRubricId)
    const nextRubric = rubrics.find((item) => item.id === nextRubricId)
    const validFocuses = new Set(getFocusOptionsForRubric(nextRubric))
    if (!validFocuses.has(focus)) {
      setFocus(BALANCED_FOCUS)
    }
  }

  function handleRoleChange(nextRole: string) {
    setRole(nextRole)
    const inferredRubricId = inferRubricId(nextRole, rubrics)
    if (inferredRubricId && inferredRubricId !== rubricName) {
      handleRubricChange(inferredRubricId)
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (loading) return

    setLoading(true)
    setError('')
    const selectedRubricId = activeRubric?.id ?? rubricName

    try {
      const created = await createSessionRequest({
        role,
        difficulty,
        max_questions: questionCount,
        focus: selectedFocus,
        rubric_name: selectedRubricId,
      })
      navigate(`/sessions/${created.id}`, {
        state: { initialSession: created },
      })
    } catch (requestError: unknown) {
      if (!handleUnauthorized(requestError)) {
        setError(getErrorMessage(requestError))
      }
    } finally {
      setLoading(false)
    }
  }

  return (
    <>
      <div className="card-heading">
        <p className="card-kicker">A MOMENT FOR YOU</p>
        <h2 id="form-heading">Set your scene</h2>
        <p className="card-subtitle">A few details help us make this interview yours.</p>
      </div>

      <form className="setup-form" onSubmit={handleSubmit} aria-labelledby="form-heading" aria-busy={loading}>
        <label className="field-label" htmlFor="role">The role you’re exploring</label>
        <div className="input-wrap role-wrap">
          <span className="input-icon" aria-hidden="true">↗</span>
          <input
            id="role"
            name="role"
            type="text"
            value={role}
            onChange={(event) => handleRoleChange(event.target.value)}
            placeholder="e.g. Backend intern"
            minLength={1}
            maxLength={120}
            required
          />
        </div>

        <div className="field-group">
          <label className="field-label" htmlFor="rubric">Interview track</label>
          <div className="input-wrap select-wrap">
            <select
              id="rubric"
              name="rubric"
              value={activeRubric?.id ?? rubricName}
              onChange={(event) => handleRubricChange(event.target.value)}
            >
              {rubrics.map((item) => (
                <option key={item.id} value={item.id}>{item.name}</option>
              ))}
            </select>
            <span className="select-chevron" aria-hidden="true">⌄</span>
          </div>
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
              value={selectedFocus}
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

        <button
          className="submit-button"
          type="submit"
          disabled={loading || !role.trim() || questionCount < 1 || questionCount > 50}
        >
          <span>{loading ? 'Preparing your interview…' : 'Begin your interview'}</span>
          {!loading && <span className="button-arrow" aria-hidden="true">↗</span>}
        </button>
        <p className="privacy-note"><span aria-hidden="true">✳</span> Your practice, your pace. No pressure, just progress.</p>
      </form>
    </>
  )
}
