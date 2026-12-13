import { useState, type FormEvent } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { getErrorMessage } from '../api/client'
import { useAuth } from '../hooks/useAuth'

type AuthPageProps = {
  mode: 'login' | 'register'
}

export function AuthPage({ mode }: AuthPageProps) {
  const { authenticate, sessionNotice, clearSessionNotice } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  const fromState = (location.state as { from?: string } | null)?.from
  const destination = fromState && fromState !== '/login' && fromState !== '/register'
    ? fromState
    : '/'

  const displayedError = error || sessionNotice

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (loading) return

    setLoading(true)
    setError('')
    clearSessionNotice()
    try {
      await authenticate(mode, { name, email, password })
      setPassword('')
      navigate(destination, { replace: true })
    } catch (requestError: unknown) {
      setError(getErrorMessage(requestError))
    } finally {
      setLoading(false)
    }
  }

  return (
    <>
      <div className="card-heading">
        <p className="card-kicker">{mode === 'login' ? 'WELCOME BACK' : 'GET STARTED'}</p>
        <h2 id="auth-heading">
          {mode === 'login' ? 'Sign in to Terravyn' : 'Create your account'}
        </h2>
        <p className="card-subtitle">
          {mode === 'login'
            ? 'Your interview sessions and coaching reports stay private to your account.'
            : 'Keep your practice transcripts, scores, and 7-day plans in one private space.'}
        </p>
      </div>

      <form className="setup-form" onSubmit={handleSubmit} aria-labelledby="auth-heading">
        {mode === 'register' && (
          <div className="field-group">
            <label className="field-label" htmlFor="auth-name">Your name</label>
            <div className="input-wrap">
              <input
                id="auth-name"
                name="name"
                type="text"
                value={name}
                onChange={(event) => setName(event.target.value)}
                placeholder="e.g. Alex Rivera"
                minLength={1}
                maxLength={120}
                autoComplete="name"
                required
              />
            </div>
          </div>
        )}

        <div className="field-group">
          <label className="field-label" htmlFor="auth-email">Email address</label>
          <div className="input-wrap">
            <input
              id="auth-email"
              name="email"
              type="email"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              placeholder="you@example.com"
              autoComplete="email"
              required
            />
          </div>
        </div>

        <div className="field-group">
          <label className="field-label" htmlFor="auth-password">Password</label>
          <div className="input-wrap">
            <input
              id="auth-password"
              name="password"
              type="password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              placeholder={mode === 'register' ? 'At least 8 characters' : 'Enter your password'}
              minLength={mode === 'register' ? 8 : 1}
              maxLength={128}
              autoComplete={mode === 'register' ? 'new-password' : 'current-password'}
              required
            />
          </div>
        </div>

        {displayedError && <p className="error-message" role="alert">{displayedError}</p>}

        <button
          className="submit-button"
          type="submit"
          disabled={
            loading
            || !email.trim()
            || !password
            || (mode === 'register' && !name.trim())
          }
        >
          <span>
            {loading
              ? (mode === 'register' ? 'Creating account…' : 'Signing in…')
              : (mode === 'register' ? 'Create account' : 'Sign in')}
          </span>
          {!loading && <span className="button-arrow" aria-hidden="true">↗</span>}
        </button>

        <div className="auth-switch">
          <span>
            {mode === 'login' ? 'New to Terravyn?' : 'Already have an account?'}
          </span>
          <Link
            className="text-button"
            to={mode === 'login' ? '/register' : '/login'}
            state={fromState ? { from: fromState } : undefined}
            onClick={() => {
              setError('')
              clearSessionNotice()
            }}
          >
            {mode === 'login' ? 'Create an account' : 'Sign in instead'}
          </Link>
        </div>
      </form>
    </>
  )
}
