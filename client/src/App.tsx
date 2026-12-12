import axios from 'axios'
import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import './App.css'

const BALANCED_FOCUS = 'Balanced interview'

type RubricCriterion = {
  name: string
  description: string
  weight: number
}

type RubricOption = {
  id: string
  name: string
  min_score: number
  max_score: number
  criteria: RubricCriterion[]
}

const FALLBACK_RUBRICS: RubricOption[] = [
  {
    id: 'backend_intern',
    name: 'Backend Intern',
    min_score: 1,
    max_score: 5,
    criteria: [
      { name: 'Programming fundamentals', description: '', weight: 0.2 },
      { name: 'API and HTTP fundamentals', description: '', weight: 0.15 },
      { name: 'Data modeling and databases', description: '', weight: 0.15 },
      { name: 'Problem solving and debugging', description: '', weight: 0.2 },
      { name: 'Testing and code quality', description: '', weight: 0.15 },
      { name: 'Security and reliability basics', description: '', weight: 0.1 },
      { name: 'Communication and learning', description: '', weight: 0.05 },
    ],
  },
  {
    id: 'frontend_intern',
    name: 'Frontend Intern',
    min_score: 1,
    max_score: 5,
    criteria: [
      { name: 'HTML and accessibility', description: '', weight: 0.2 },
      { name: 'CSS and responsive design', description: '', weight: 0.18 },
      { name: 'JavaScript fundamentals', description: '', weight: 0.18 },
      { name: 'Component architecture', description: '', weight: 0.16 },
      { name: 'State and data fetching', description: '', weight: 0.12 },
      { name: 'Testing and debugging', description: '', weight: 0.11 },
      { name: 'Performance and web standards', description: '', weight: 0.05 },
    ],
  },
  {
    id: 'ai_intern',
    name: 'AI Intern',
    min_score: 1,
    max_score: 5,
    criteria: [
      { name: 'Python and programming fundamentals', description: '', weight: 0.16 },
      { name: 'Data and preprocessing', description: '', weight: 0.16 },
      { name: 'Machine learning concepts', description: '', weight: 0.18 },
      { name: 'LLM application design', description: '', weight: 0.16 },
      { name: 'Evaluation and experimentation', description: '', weight: 0.14 },
      { name: 'Responsible AI', description: '', weight: 0.1 },
      { name: 'Communication and learning', description: '', weight: 0.1 },
    ],
  },
]

function inferRubricId(role: string, rubrics: RubricOption[]): string | null {
  const normalizedRole = role.toLowerCase()
  const availableIds = new Set(rubrics.map((rubric) => rubric.id))

  if (
    availableIds.has('frontend_intern')
    && (normalizedRole.includes('frontend') || normalizedRole.includes('front-end'))
  ) {
    return 'frontend_intern'
  }
  if (
    availableIds.has('ai_intern')
    && /\b(ai|artificial intelligence|machine learning)\b/.test(normalizedRole)
  ) {
    return 'ai_intern'
  }
  if (
    availableIds.has('backend_intern')
    && (normalizedRole.includes('backend') || normalizedRole.includes('back-end'))
  ) {
    return 'backend_intern'
  }

  const matched = rubrics.find((rubric) => (
    normalizedRole.includes(rubric.name.toLowerCase())
    || normalizedRole.includes(rubric.id.replace(/_/g, ' ').toLowerCase())
  ))
  return matched ? matched.id : null
}

function getFocusOptionsForRubric(rubric: RubricOption | undefined): string[] {
  return [BALANCED_FOCUS, ...(rubric?.criteria.map((criterion) => criterion.name) ?? [])]
}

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
  min_score?: number
  max_score?: number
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

type CoachReport = {
  overall_score: number
  strengths: string[]
  weaknesses: string[]
  ideal_answers: { question: string; answer: string }[]
  seven_day_plan: { day: number; focus: string; action: string }[]
}

type SessionSummary = {
  id: string
  role: string
  difficulty: Difficulty
  question_count: number
  max_questions: number
  finished: boolean
  min_score?: number
  max_score?: number
  overall_score?: number | null
  created_at?: string | null
  updated_at?: string | null
  completed_at?: string | null
}

type TurnEvaluation = {
  technical_evaluation: AnswerEvaluation['technical_evaluation']
  hr_evaluation: AnswerEvaluation['hr_evaluation']
  follow_up: boolean
  difficulty_raised: boolean
}

type SessionDetail = Session & {
  rubric_name: string
  finished: boolean
  report: CoachReport | null
  evaluations: TurnEvaluation[]
  created_at?: string | null
  updated_at?: string | null
  completed_at?: string | null
}

function formatSessionDate(iso?: string | null): string | null {
  if (!iso) return null
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return null
  return date.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}

function computeSubScores(
  turns: Array<{
    technical_evaluation: AnswerEvaluation['technical_evaluation']
    hr_evaluation: AnswerEvaluation['hr_evaluation']
  }>,
): { technicalAverage: number | null; communicationAverage: number | null } {
  if (turns.length === 0) {
    return { technicalAverage: null, communicationAverage: null }
  }
  const technicalAverage =
    turns.reduce((total, item) => total + item.technical_evaluation.score, 0) / turns.length
  const communicationAverage =
    turns.reduce(
      (total, item) =>
        total
        + item.hr_evaluation.structure_score
        + item.hr_evaluation.clarity_score
        + item.hr_evaluation.confidence_score,
      0,
    ) / (turns.length * 3)
  return { technicalAverage, communicationAverage }
}

const HISTORY_PAGE_SIZE = 20
const MAX_ANSWER_LENGTH = 4000

function getSessionIdFromUrl(): string | null {
  return new URLSearchParams(window.location.search).get('session')
}

function syncSessionUrl(sessionId: string | null) {
  const url = new URL(window.location.href)
  if (sessionId) {
    url.searchParams.set('session', sessionId)
  } else {
    url.searchParams.delete('session')
  }
  window.history.replaceState(null, '', url.toString())
}

function hydrateSessionMessages(detail: SessionDetail): ChatMessage[] {
  let candidateIndex = 0
  return detail.transcript.map((message, index) => {
    if (message.role !== 'candidate') {
      return { role: 'interviewer', content: message.content }
    }
    const turn = detail.evaluations[candidateIndex]
    candidateIndex += 1
    if (!turn) {
      return { role: 'candidate', content: message.content }
    }
    const nextMessage = detail.transcript[index + 1]
    return {
      role: 'candidate',
      content: message.content,
      evaluation: {
        technical_evaluation: turn.technical_evaluation,
        hr_evaluation: turn.hr_evaluation,
        next_question: nextMessage?.role === 'interviewer' ? nextMessage.content : null,
        report_ready: candidateIndex >= detail.max_questions,
        follow_up: turn.follow_up,
        difficulty_raised: turn.difficulty_raised,
      },
    }
  })
}

type UserAccount = {
  id: string
  name: string
  email: string
  created_at: string
}

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL ?? '').trim().replace(/\/+$/, '')

function apiUrl(path: string): string {
  return `${API_BASE_URL}${path}`
}

axios.defaults.baseURL = API_BASE_URL
axios.defaults.withCredentials = true

function getErrorMessage(error: unknown): string {
  if (axios.isAxiosError<{ detail?: unknown }>(error)) {
    const detail = error.response?.data?.detail
    if (typeof detail === 'string') return detail
    if (Array.isArray(detail)) {
      const messages = detail.flatMap((item) => {
        if (
          typeof item === 'object'
          && item !== null
          && 'msg' in item
          && typeof item.msg === 'string'
        ) {
          return [item.msg]
        }
        return []
      })
      if (messages.length > 0) return messages.join(' ')
    }
    return 'Your request could not be completed. Please try again.'
  }
  return 'Something went wrong. Please try again.'
}

function App() {
  const [user, setUser] = useState<UserAccount | null>(null)
  const [authChecking, setAuthChecking] = useState(true)
  const [authMode, setAuthMode] = useState<'login' | 'register'>('login')
  const [authName, setAuthName] = useState('')
  const [authEmail, setAuthEmail] = useState('')
  const [authPassword, setAuthPassword] = useState('')
  const [authLoading, setAuthLoading] = useState(false)
  const [authError, setAuthError] = useState('')
  const [role, setRole] = useState('Backend Intern')
  const [rubrics, setRubrics] = useState<RubricOption[]>(FALLBACK_RUBRICS)
  const [rubricName, setRubricName] = useState('backend_intern')
  const [difficulty, setDifficulty] = useState<Difficulty>('medium')
  const [questionCount, setQuestionCount] = useState(10)
  const [focus, setFocus] = useState(BALANCED_FOCUS)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [session, setSession] = useState<Session | null>(null)
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [answer, setAnswer] = useState('')
  const [streamingQuestion, setStreamingQuestion] = useState<string | null>(null)
  const [answeredCount, setAnsweredCount] = useState(0)
  const [complete, setComplete] = useState(false)
  const [report, setReport] = useState<CoachReport | null>(null)
  const [reportLoading, setReportLoading] = useState(false)
  const [view, setView] = useState<'studio' | 'history'>('studio')
  const [historySessions, setHistorySessions] = useState<SessionSummary[]>([])
  const [historyTotal, setHistoryTotal] = useState(0)
  const [historyLoading, setHistoryLoading] = useState(false)
  const [historyLoadingMore, setHistoryLoadingMore] = useState(false)
  const [deletingSessionId, setDeletingSessionId] = useState<string | null>(null)
  const [historyLoadingMessage, setHistoryLoadingMessage] = useState('Loading your sessions…')
  const [historyError, setHistoryError] = useState('')
  const [historyWarning, setHistoryWarning] = useState('')
  const [selectedHistoryDetail, setSelectedHistoryDetail] = useState<SessionDetail | null>(null)
  const [questionElapsedSeconds, setQuestionElapsedSeconds] = useState(0)
  const questionStartedAtRef = useRef<number | null>(null)
  const questionElapsedBaseRef = useRef(0)
  const accessTokenRef = useRef<string | null>(null)
  const chatEndRef = useRef<HTMLDivElement>(null)
  const currentQuestion = messages.filter((message) => message.role === 'interviewer').length
  const currentInterviewerMessage = [...messages].reverse().find((message) => message.role === 'interviewer')
  const activeSessionId = session?.id
  const activeRubric = rubrics.find((item) => item.id === rubricName) ?? rubrics[0]
  const focusOptions = useMemo(
    () => getFocusOptionsForRubric(activeRubric),
    [activeRubric],
  )
  const selectedFocus = focusOptions.includes(focus) ? focus : BALANCED_FOCUS

  useEffect(() => {
    let cancelled = false

    async function loadSessionUser() {
      try {
        const response = await axios.get<UserAccount>('/api/auth/me')
        if (cancelled) return
        setUser(response.data)

        const pendingSessionId = getSessionIdFromUrl()
        if (pendingSessionId) {
          try {
            const sessionResponse = await axios.get<SessionDetail>(
              `/api/sessions/${pendingSessionId}`,
            )
            if (!cancelled) {
              applySessionDetail(sessionResponse.data)
            }
          } catch {
            if (!cancelled) {
              syncSessionUrl(null)
            }
          }
        }
      } catch {
        if (!cancelled) {
          setUser(null)
        }
      } finally {
        if (!cancelled) {
          setAuthChecking(false)
        }
      }
    }

    async function loadRubrics() {
      try {
        const response = await axios.get<RubricOption[]>('/api/rubrics')
        if (cancelled || response.data.length === 0) return
        setRubrics(response.data)
        setRubricName((currentId) => (
          response.data.some((item) => item.id === currentId)
            ? currentId
            : response.data[0].id
        ))
      } catch {
        // Keep built-in per-rubric fallback definitions if rubric discovery is unavailable.
      }
    }

    loadSessionUser()
    loadRubrics()
    return () => {
      cancelled = true
    }
  }, [])

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [messages, loading, streamingQuestion])

  useEffect(() => {
    if (!activeSessionId || complete || loading || reportLoading || currentQuestion === 0) return

    const intervalId = window.setInterval(() => {
      const startedAt = questionStartedAtRef.current
      if (startedAt !== null) {
        setQuestionElapsedSeconds(
          questionElapsedBaseRef.current + Math.floor((Date.now() - startedAt) / 1000),
        )
      }
    }, 1000)

    return () => window.clearInterval(intervalId)
  }, [activeSessionId, complete, loading, reportLoading, currentQuestion])

  function startQuestionTimer() {
    questionElapsedBaseRef.current = 0
    questionStartedAtRef.current = Date.now()
    setQuestionElapsedSeconds(0)
  }

  function pauseQuestionTimer() {
    const startedAt = questionStartedAtRef.current
    if (startedAt === null) return

    questionElapsedBaseRef.current += Math.floor((Date.now() - startedAt) / 1000)
    questionStartedAtRef.current = null
    setQuestionElapsedSeconds(questionElapsedBaseRef.current)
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

  function applySessionDetail(detail: SessionDetail) {
    const isComplete = detail.finished || detail.question_count >= detail.max_questions
    setSession(detail)
    setMessages(hydrateSessionMessages(detail))
    setAnsweredCount(detail.question_count)
    setComplete(isComplete)
    setReport(detail.report)
    setAnswer('')
    setError('')
    setView('studio')
    setSelectedHistoryDetail(null)
    syncSessionUrl(detail.id)
    if (isComplete) {
      questionElapsedBaseRef.current = 0
      questionStartedAtRef.current = null
      setQuestionElapsedSeconds(0)
    } else {
      startQuestionTimer()
    }
  }

  function clearSessionState() {
    setSession(null)
    setMessages([])
    setAnswer('')
    setStreamingQuestion(null)
    setAnsweredCount(0)
    setComplete(false)
    setReport(null)
    setReportLoading(false)
    setView('studio')
    setHistorySessions([])
    setHistoryTotal(0)
    setSelectedHistoryDetail(null)
    setHistoryError('')
    setHistoryWarning('')
    setError('')
    syncSessionUrl(null)
    questionElapsedBaseRef.current = 0
    questionStartedAtRef.current = null
    setQuestionElapsedSeconds(0)
  }

  function setAuthToken(token: string | null) {
    accessTokenRef.current = token
    if (token) {
      axios.defaults.headers.common.Authorization = `Bearer ${token}`
    } else {
      delete axios.defaults.headers.common.Authorization
    }
  }

  function handleUnauthorizedError(requestError: unknown): boolean {
    if (axios.isAxiosError(requestError) && requestError.response?.status === 401) {
      setAuthToken(null)
      setUser(null)
      clearSessionState()
      setAuthError('Your session expired. Please sign in again.')
      return true
    }
    return false
  }

  async function handleAuthSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (authLoading) return

    setAuthLoading(true)
    setAuthError('')
    try {
      const endpoint = authMode === 'register' ? '/api/auth/register' : '/api/auth/login'
      const payload = authMode === 'register'
        ? { name: authName, email: authEmail, password: authPassword }
        : { email: authEmail, password: authPassword }
      const response = await axios.post<{ user: UserAccount; access_token?: string }>(endpoint, payload)
      if (response.data.access_token) {
        setAuthToken(response.data.access_token)
      }
      setUser(response.data.user)
      setAuthPassword('')
      clearSessionState()
    } catch (requestError: unknown) {
      setAuthError(getErrorMessage(requestError))
    } finally {
      setAuthLoading(false)
    }
  }

  async function handleLogout() {
    try {
      await axios.post('/api/auth/logout')
    } catch {
      // Clear local user state even if logout request fails.
    }
    setAuthToken(null)
    setUser(null)
    clearSessionState()
    setAuthError('')
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setLoading(true)
    setError('')
    setSession(null)

    const selectedRubricId = activeRubric?.id ?? rubricName

    try {
      const response = await axios.post<Session>('/api/sessions', {
        role,
        difficulty,
        max_questions: questionCount,
        focus: selectedFocus,
        rubric_name: selectedRubricId,
      })
      setSession(response.data)
      setMessages(response.data.transcript)
      setAnsweredCount(response.data.question_count)
      setComplete(false)
      setReport(null)
      setAnswer('')
      syncSessionUrl(response.data.id)
      startQuestionTimer()
    } catch (requestError: unknown) {
      if (!handleUnauthorizedError(requestError)) {
        setError(getErrorMessage(requestError))
      }
    } finally {
      setLoading(false)
    }
  }

  async function handleAnswerSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!session || !answer.trim() || loading || reportLoading || complete) return

    const trimmedAnswer = answer.trim()
    pauseQuestionTimer()
    setLoading(true)
    setError('')
    setStreamingQuestion(null)

    let candidateInserted = false
    let finished = false

    const upsertCandidateEvaluation = (evaluation: AnswerEvaluation) => {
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
      const streamHeaders: Record<string, string> = {
        'Content-Type': 'application/json',
      }
      if (accessTokenRef.current) {
        streamHeaders.Authorization = `Bearer ${accessTokenRef.current}`
      }
      const response = await fetch(apiUrl(`/api/sessions/${session.id}/answer/stream`), {
        method: 'POST',
        credentials: 'include',
        headers: streamHeaders,
        body: JSON.stringify({ answer }),
      })

      if (!response.ok) {
        if (response.status === 401) {
          setAuthToken(null)
          setUser(null)
          clearSessionState()
          setAuthError('Your session expired. Please sign in again.')
          return
        }
        let detail = 'Your request could not be completed. Please try again.'
        try {
          const payload = (await response.json()) as { detail?: unknown }
          if (typeof payload.detail === 'string') {
            detail = payload.detail
          } else if (Array.isArray(payload.detail)) {
            const messagesList = payload.detail
              .map((item) => (typeof item === 'object' && item !== null && 'msg' in item && typeof item.msg === 'string' ? item.msg : ''))
              .filter(Boolean)
            if (messagesList.length > 0) detail = messagesList.join(' ')
          }
        } catch {
          // Use fallback error message when response body is not JSON.
        }
        throw new Error(detail)
      }

      if (!response.body) {
        throw new Error('Streaming response is unavailable.')
      }

      const reader = response.body.getReader()
      const decoder = new TextDecoder()
      let buffer = ''

      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        buffer += decoder.decode(value, { stream: true })
        buffer = buffer.replace(/\r\n/g, '\n')

        let boundaryIndex = buffer.indexOf('\n\n')
        while (boundaryIndex !== -1) {
          const rawEvent = buffer.slice(0, boundaryIndex)
          buffer = buffer.slice(boundaryIndex + 2)
          boundaryIndex = buffer.indexOf('\n\n')

          let eventName = 'message'
          const dataLines: string[] = []
          for (const line of rawEvent.split('\n')) {
            if (line.startsWith('event:')) {
              eventName = line.slice(6).trim()
            } else if (line.startsWith('data:')) {
              dataLines.push(line.slice(5).trimStart())
            }
          }
          if (dataLines.length === 0) continue

          const parsed = JSON.parse(dataLines.join('\n')) as Record<string, unknown>
          if (eventName === 'evaluation') {
            upsertCandidateEvaluation({
              technical_evaluation: parsed.technical_evaluation as AnswerEvaluation['technical_evaluation'],
              hr_evaluation: parsed.hr_evaluation as AnswerEvaluation['hr_evaluation'],
              next_question: null,
              report_ready: false,
              follow_up: Boolean(parsed.follow_up),
              difficulty_raised: Boolean(parsed.difficulty_raised),
            })
            setAnswer('')
          } else if (eventName === 'question_delta') {
            const delta = typeof parsed.delta === 'string' ? parsed.delta : ''
            if (delta) {
              setStreamingQuestion((prev) => (prev ?? '') + delta)
            }
          } else if (eventName === 'done') {
            const donePayload = parsed as unknown as AnswerEvaluation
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
              startQuestionTimer()
            }
            finished = true
          } else if (eventName === 'error') {
            const detail = typeof parsed.detail === 'string'
              ? parsed.detail
              : 'Something went wrong. Please try again.'
            throw new Error(detail)
          }
        }
      }

      if (!finished) {
        throw new Error('The interview stream ended unexpectedly. Please try again.')
      }
    } catch (requestError: unknown) {
      if (candidateInserted && !finished) {
        setMessages((currentMessages) => currentMessages.slice(0, -1))
        setAnswer(trimmedAnswer)
      }
      setStreamingQuestion(null)
      questionStartedAtRef.current = Date.now()
      setError(
        requestError instanceof Error && requestError.message
          ? requestError.message
          : getErrorMessage(requestError),
      )
    } finally {
      setLoading(false)
    }
  }

  async function handleFinishInterview() {
    if (!session || loading || reportLoading || answeredCount < 1) return

    pauseQuestionTimer()
    setReportLoading(true)
    setError('')
    try {
      const response = await axios.post<{ id: string; report: CoachReport }>(
        `/api/sessions/${session.id}/finish`,
      )
      setComplete(true)
      setReport(response.data.report)
      questionElapsedBaseRef.current = 0
      questionStartedAtRef.current = null
      setQuestionElapsedSeconds(0)
    } catch (requestError: unknown) {
      if (!handleUnauthorizedError(requestError)) {
        if (!complete) {
          questionStartedAtRef.current = Date.now()
        }
        setError(getErrorMessage(requestError))
      }
    } finally {
      setReportLoading(false)
    }
  }

  async function openHistory() {
    setView('history')
    setHistoryError('')
    setHistoryWarning('')
    setHistoryLoadingMessage('Loading your sessions…')
    setHistorySessions([])
    setHistoryTotal(0)
    setSelectedHistoryDetail(null)
    setHistoryLoading(true)
    try {
      const response = await axios.get<SessionSummary[]>('/api/sessions', {
        params: { limit: HISTORY_PAGE_SIZE, offset: 0 },
      })
      const totalHeader = Number(response.headers['x-total-count'])
      setHistorySessions(response.data)
      setHistoryTotal(Number.isFinite(totalHeader) ? totalHeader : response.data.length)
    } catch (requestError: unknown) {
      if (!handleUnauthorizedError(requestError)) {
        setHistoryError(getErrorMessage(requestError))
      }
    } finally {
      setHistoryLoading(false)
    }
  }

  async function loadMoreHistory() {
    if (historyLoadingMore || historySessions.length >= historyTotal) return
    setHistoryLoadingMore(true)
    setHistoryError('')
    try {
      const response = await axios.get<SessionSummary[]>('/api/sessions', {
        params: { limit: HISTORY_PAGE_SIZE, offset: historySessions.length },
      })
      const totalHeader = Number(response.headers['x-total-count'])
      setHistorySessions((current) => [...current, ...response.data])
      if (Number.isFinite(totalHeader)) {
        setHistoryTotal(totalHeader)
      }
    } catch (requestError: unknown) {
      if (!handleUnauthorizedError(requestError)) {
        setHistoryError(getErrorMessage(requestError))
      }
    } finally {
      setHistoryLoadingMore(false)
    }
  }

  async function openHistorySession(summary: SessionSummary) {
    setHistoryLoading(true)
    setHistoryLoadingMessage(
      summary.finished ? 'Loading this session report…' : 'Resuming your interview…',
    )
    setHistoryError('')
    setHistoryWarning('')
    try {
      const response = await axios.get<SessionDetail>(
        `/api/sessions/${summary.id}`,
      )
      if (response.data.finished && response.data.report) {
        setSelectedHistoryDetail(response.data)
      } else {
        applySessionDetail(response.data)
      }
    } catch (requestError: unknown) {
      if (!handleUnauthorizedError(requestError)) {
        setHistoryError(getErrorMessage(requestError))
      }
    } finally {
      setHistoryLoading(false)
    }
  }

  async function deleteHistorySession(sessionId: string) {
    if (deletingSessionId) return
    setDeletingSessionId(sessionId)
    setHistoryError('')
    try {
      await axios.delete(`/api/sessions/${sessionId}`)
      setHistorySessions((current) => current.filter((item) => item.id !== sessionId))
      setHistoryTotal((total) => Math.max(0, total - 1))
      if (session?.id === sessionId) {
        setSession(null)
        setMessages([])
        setAnsweredCount(0)
        setComplete(false)
        setReport(null)
        syncSessionUrl(null)
      }
    } catch (requestError: unknown) {
      if (!handleUnauthorizedError(requestError)) {
        setHistoryError(getErrorMessage(requestError))
      }
    } finally {
      setDeletingSessionId(null)
    }
  }

  function resetInterview() {
    setSession(null)
    setMessages([])
    setAnswer('')
    setStreamingQuestion(null)
    setAnsweredCount(0)
    setComplete(false)
    setReport(null)
    setReportLoading(false)
    setView('studio')
    setSelectedHistoryDetail(null)
    setError('')
    syncSessionUrl(null)
    questionElapsedBaseRef.current = 0
    questionStartedAtRef.current = null
    setQuestionElapsedSeconds(0)
  }

  const selectedDifficulty = difficulties.find((option) => option.value === difficulty)
  const evaluations = messages.flatMap((message) => message.evaluation ? [message.evaluation] : [])
  const formattedQuestionTime = [
    Math.floor(questionElapsedSeconds / 60),
    questionElapsedSeconds % 60,
  ].map((part) => String(part).padStart(2, '0')).join(':')
  const { technicalAverage, communicationAverage } = computeSubScores(evaluations)
  const historySubScores = computeSubScores(selectedHistoryDetail?.evaluations ?? [])
  const sessionMinScore = session?.min_score ?? activeRubric?.min_score ?? 1
  const sessionMaxScore = session?.max_score ?? activeRubric?.max_score ?? 5
  const scoredHistorySessions = [...historySessions]
    .filter(
      (summary): summary is SessionSummary & { overall_score: number } => (
        summary.finished && typeof summary.overall_score === 'number'
      ),
    )
    .sort((left, right) => {
      const leftTime = Date.parse(left.completed_at ?? left.created_at ?? '')
      const rightTime = Date.parse(right.completed_at ?? right.created_at ?? '')
      if (Number.isFinite(leftTime) && Number.isFinite(rightTime)) {
        return leftTime - rightTime
      }
      return 0
    })
  const distinctChartMaxScores = new Set(
    scoredHistorySessions.map((summary) => summary.max_score ?? 5),
  )
  const hasMixedScales = distinctChartMaxScores.size > 1
  const chartMaxScore = hasMixedScales
    ? 100
    : (scoredHistorySessions[0]?.max_score ?? 5)
  const chartScaleLabel = hasMixedScales ? 'Score (%)' : `Score / ${chartMaxScore}`
  const chartTicks = chartMaxScore <= 10
    ? Array.from({ length: chartMaxScore + 1 }, (_, index) => index)
    : undefined
  const progressData = scoredHistorySessions.map((summary, index) => {
    const itemMax = summary.max_score ?? 5
    return {
      session: `S${index + 1}`,
      score: hasMixedScales
        ? Math.round((summary.overall_score / itemMax) * 100)
        : summary.overall_score,
      role: summary.role,
    }
  })

  function renderReportContent(
    reportData: CoachReport,
    subScores: { technicalAverage: number | null; communicationAverage: number | null },
    idPrefix: string,
    scale: { minScore: number; maxScore: number },
  ) {
    const scoreCards = [
      {
        label: 'Overall',
        score: reportData.overall_score,
        maxScore: scale.maxScore,
        isInteger: true,
        description: 'Coach score',
      },
      {
        label: 'Technical',
        score: subScores.technicalAverage,
        maxScore: scale.maxScore,
        isInteger: false,
        description: 'Average answer score',
      },
      {
        label: 'Communication',
        score: subScores.communicationAverage,
        maxScore: 5,
        isInteger: false,
        description: scale.maxScore === 5
          ? 'Structure, clarity, confidence'
          : 'Structure, clarity, confidence (/5)',
      },
    ]

    return (
      <>
        <section className="report-score-section" aria-labelledby={`${idPrefix}-score-heading`}>
          <div className="report-section-heading">
            <div>
              <p className="card-kicker">THE BIG PICTURE</p>
              <h3 id={`${idPrefix}-score-heading`}>Your scores</h3>
            </div>
            <span className="score-scale">
              {scale.minScore === 1 ? `Out of ${scale.maxScore}` : `Scale ${scale.minScore}–${scale.maxScore}`}
            </span>
          </div>
          <div className="score-grid">
            {scoreCards.map((item) => (
              <div className="score-card" key={item.label}>
                <span className="score-label">{item.label}</span>
                <strong>
                  {item.score === null
                    ? '—'
                    : (item.isInteger ? String(item.score) : item.score.toFixed(1))}
                </strong>
                <span className="score-description">{item.description}</span>
                <span
                  className="score-meter"
                  role="meter"
                  aria-label={`${item.label} score`}
                  aria-valuemin={0}
                  aria-valuemax={item.maxScore}
                  aria-valuenow={item.score ?? 0}
                >
                  <span
                    style={{
                      width: `${Math.max(0, Math.min(100, ((item.score ?? 0) / item.maxScore) * 100))}%`,
                    }}
                  />
                </span>
              </div>
            ))}
          </div>
        </section>

        <section className="report-section" aria-labelledby={`${idPrefix}-strengths-heading`}>
          <h3 id={`${idPrefix}-strengths-heading`}>What went well</h3>
          <ul className="report-list strengths-list">
            {reportData.strengths.map((strength) => <li key={strength}>{strength}</li>)}
          </ul>
        </section>

        <section className="report-section" aria-labelledby={`${idPrefix}-weaknesses-heading`}>
          <h3 id={`${idPrefix}-weaknesses-heading`}>Room to grow</h3>
          <ul className="report-list weaknesses-list">
            {reportData.weaknesses.map((weakness) => <li key={weakness}>{weakness}</li>)}
          </ul>
        </section>

        <section className="report-section" aria-labelledby={`${idPrefix}-ideal-answers-heading`}>
          <div className="report-section-heading">
            <div>
              <p className="card-kicker">LEARN BY EXAMPLE</p>
              <h3 id={`${idPrefix}-ideal-answers-heading`}>Ideal answers</h3>
            </div>
          </div>
          <div className="ideal-answer-list">
            {reportData.ideal_answers.map((item, index) => (
              <details className="ideal-answer" key={`${item.question}-${index}`}>
                <summary>
                  <span className="answer-number">{String(index + 1).padStart(2, '0')}</span>
                  {item.question}
                </summary>
                <p>{item.answer}</p>
              </details>
            ))}
          </div>
        </section>

        <section className="report-section practice-section" aria-labelledby={`${idPrefix}-practice-heading`}>
          <p className="card-kicker">SMALL STEPS, REAL MOMENTUM</p>
          <h3 id={`${idPrefix}-practice-heading`}>Your 7-day practice plan</h3>
          <ol className="practice-plan">
            {reportData.seven_day_plan.map((item) => (
              <li className="practice-day" key={item.day}>
                <span className="practice-day-number">DAY {item.day}</span>
                <div>
                  <h4>{item.focus}</h4>
                  <p>{item.action}</p>
                </div>
              </li>
            ))}
          </ol>
        </section>
      </>
    )
  }

  return (
    <main className="page-shell">
      <header className="topbar">
        <button
          className="wordmark wordmark-button"
          type="button"
          aria-label="Terravyn home"
          onClick={resetInterview}
        >
          <span className="wordmark-icon" aria-hidden="true">T</span>
          terravyn
        </button>
        <div className="topbar-actions">
          {user && view === 'studio' && (
            <button className="history-link" type="button" onClick={openHistory}>
              History
            </button>
          )}
          {user && (
            <>
              <span className="topbar-user" title={user.email}>{user.name}</span>
              <button className="history-link" type="button" onClick={handleLogout}>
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
            <div className={`step-item${session ? '' : ' active'}`}><span className="step-number">01</span><span>Set your direction</span></div>
            <span className="step-connector" aria-hidden="true" />
            <div className={`step-item${session ? ' active' : ''}`}><span className="step-number">02</span><span>Find your rhythm</span></div>
            <span className="step-connector" aria-hidden="true" />
            <div className={`step-item${report ? ' active' : ''}`}><span className="step-number">03</span><span>Grow with insight</span></div>
          </div>
          <div className="quote-card">
            <span className="quote-mark" aria-hidden="true">“</span>
            <p>Every great answer starts with the space to think.</p>
            <span className="quote-caption">A little room goes a long way</span>
          </div>
        </div>

        <div
          className="form-card"
          aria-busy={authChecking || authLoading || loading || reportLoading || historyLoading}
        >
          {authChecking ? (
            <div className="history-panel">
              <p className="history-status" role="status">Checking your session…</p>
            </div>
          ) : !user ? (
            <>
              <div className="card-heading">
                <p className="card-kicker">{authMode === 'login' ? 'WELCOME BACK' : 'GET STARTED'}</p>
                <h2 id="auth-heading">
                  {authMode === 'login' ? 'Sign in to Terravyn' : 'Create your account'}
                </h2>
                <p className="card-subtitle">
                  {authMode === 'login'
                    ? 'Your interview sessions and coaching reports stay private to your account.'
                    : 'Keep your practice transcripts, scores, and 7-day plans in one private space.'}
                </p>
              </div>

              <form className="setup-form" onSubmit={handleAuthSubmit} aria-labelledby="auth-heading">
                {authMode === 'register' && (
                  <div className="field-group">
                    <label className="field-label" htmlFor="auth-name">Your name</label>
                    <div className="input-wrap">
                      <input
                        id="auth-name"
                        name="name"
                        type="text"
                        value={authName}
                        onChange={(event) => setAuthName(event.target.value)}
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
                      value={authEmail}
                      onChange={(event) => setAuthEmail(event.target.value)}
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
                      value={authPassword}
                      onChange={(event) => setAuthPassword(event.target.value)}
                      placeholder={authMode === 'register' ? 'At least 8 characters' : 'Enter your password'}
                      minLength={authMode === 'register' ? 8 : 1}
                      maxLength={128}
                      autoComplete={authMode === 'register' ? 'new-password' : 'current-password'}
                      required
                    />
                  </div>
                </div>

                {authError && <p className="error-message" role="alert">{authError}</p>}

                <button
                  className="submit-button"
                  type="submit"
                  disabled={
                    authLoading
                    || !authEmail.trim()
                    || !authPassword
                    || (authMode === 'register' && !authName.trim())
                  }
                >
                  <span>
                    {authLoading
                      ? (authMode === 'register' ? 'Creating account…' : 'Signing in…')
                      : (authMode === 'register' ? 'Create account' : 'Sign in')}
                  </span>
                  {!authLoading && <span className="button-arrow" aria-hidden="true">↗</span>}
                </button>

                <div className="auth-switch">
                  <span>
                    {authMode === 'login' ? 'New to Terravyn?' : 'Already have an account?'}
                  </span>
                  <button
                    className="text-button"
                    type="button"
                    onClick={() => {
                      setAuthMode((mode) => (mode === 'login' ? 'register' : 'login'))
                      setAuthError('')
                    }}
                  >
                    {authMode === 'login' ? 'Create an account' : 'Sign in instead'}
                  </button>
                </div>
              </form>
            </>
          ) : view === 'history' ? (
            selectedHistoryDetail && selectedHistoryDetail.report ? (
              <div className="report-panel">
                <button
                  className="text-button history-back"
                  type="button"
                  onClick={() => setSelectedHistoryDetail(null)}
                >
                  ← Back to history
                </button>
                <div className="report-heading">
                  <p className="card-kicker">PAST SESSION REPORT</p>
                  <h2>{selectedHistoryDetail.role}</h2>
                  <p className="card-subtitle">
                    {difficulties.find((item) => item.value === selectedHistoryDetail.difficulty)?.label ?? selectedHistoryDetail.difficulty}
                    {' · '}
                    {selectedHistoryDetail.question_count} {selectedHistoryDetail.question_count === 1 ? 'question' : 'questions'}
                    {formatSessionDate(selectedHistoryDetail.completed_at ?? selectedHistoryDetail.created_at)
                      ? ` · ${formatSessionDate(selectedHistoryDetail.completed_at ?? selectedHistoryDetail.created_at)}`
                      : ''}
                  </p>
                </div>
                {renderReportContent(
                  selectedHistoryDetail.report,
                  historySubScores,
                  'history',
                  {
                    minScore: selectedHistoryDetail.min_score ?? 1,
                    maxScore: selectedHistoryDetail.max_score ?? 5,
                  },
                )}
                <button className="submit-button history-studio-button" type="button" onClick={resetInterview}>
                  <span>Start a new interview</span>
                  <span className="button-arrow" aria-hidden="true">↗</span>
                </button>
              </div>
            ) : (
              <div className="history-panel">
                <div className="history-heading">
                  <div>
                    <p className="card-kicker">YOUR JOURNEY</p>
                    <h2>Past sessions</h2>
                  </div>
                  <button className="text-button" type="button" onClick={resetInterview}>
                    New interview <span aria-hidden="true">↗</span>
                  </button>
                </div>
                {historyError && historySessions.length > 0 && (
                  <p className="error-message" role="alert">{historyError}</p>
                )}
                {historyWarning && <p className="history-warning" role="status">{historyWarning}</p>}
                {historyLoading ? (
                  <p className="history-status" role="status">{historyLoadingMessage}</p>
                ) : historyError && historySessions.length === 0 ? (
                  <div className="history-empty history-error-state">
                    <h3>We couldn’t load your history</h3>
                    <p>{historyError}</p>
                    <button className="submit-button" type="button" onClick={openHistory}>
                      <span>Try again</span>
                      <span className="button-arrow" aria-hidden="true">↻</span>
                    </button>
                  </div>
                ) : historySessions.length === 0 ? (
                  <div className="history-empty">
                    <span className="history-empty-icon" aria-hidden="true">↗</span>
                    <h3>No sessions yet</h3>
                    <p>Your completed interviews will be kept here with their scores.</p>
                    <button className="submit-button" type="button" onClick={resetInterview}>
                      <span>Start your first interview</span>
                      <span className="button-arrow" aria-hidden="true">↗</span>
                    </button>
                  </div>
                ) : (
                  <>
                    {progressData.length >= 2 ? (
                      <section className="progress-chart-section" aria-labelledby="progress-heading">
                        <div className="progress-chart-heading">
                          <div>
                            <p className="card-kicker">YOUR MOMENTUM</p>
                            <h3 id="progress-heading">Progress across sessions</h3>
                          </div>
                          <span className="progress-chart-scale">{chartScaleLabel}</span>
                        </div>
                        <div className="progress-chart" role="img" aria-label="Line chart of overall scores across finished sessions">
                          <ResponsiveContainer width="100%" height="100%">
                            <LineChart data={progressData} margin={{ top: 8, right: 8, bottom: 0, left: -24 }}>
                              <CartesianGrid stroke="#e8ece6" strokeDasharray="3 3" vertical={false} />
                              <XAxis
                                dataKey="session"
                                axisLine={false}
                                tickLine={false}
                                tick={{ fill: '#91a095', fontSize: 9 }}
                              />
                              <YAxis
                                domain={[0, chartMaxScore]}
                                ticks={chartTicks}
                                axisLine={false}
                                tickLine={false}
                                tick={{ fill: '#91a095', fontSize: 9 }}
                              />
                              <Tooltip
                                cursor={{ stroke: '#b6c8bc', strokeDasharray: '3 3' }}
                                contentStyle={{
                                  border: '1px solid #e3e8e1',
                                  borderRadius: '6px',
                                  boxShadow: '0 8px 20px rgba(37, 56, 46, 0.08)',
                                  fontSize: '10px',
                                }}
                              />
                              <Line
                                type="monotone"
                                dataKey="score"
                                stroke="#2f6855"
                                strokeWidth={2}
                                dot={{ r: 3.5, fill: '#ffffff', stroke: '#2f6855', strokeWidth: 2 }}
                                activeDot={{ r: 5, fill: '#2f6855', stroke: '#ffffff', strokeWidth: 2 }}
                              />
                            </LineChart>
                          </ResponsiveContainer>
                        </div>
                      </section>
                    ) : (
                      <section className="progress-chart-section progress-chart-empty">
                        <div className="progress-chart-heading">
                          <div>
                            <p className="card-kicker">YOUR MOMENTUM</p>
                            <h3>Progress across sessions</h3>
                          </div>
                          <span className="progress-chart-scale">{chartScaleLabel}</span>
                        </div>
                        <p role="status">
                          {progressData.length === 1
                            ? 'Complete one more interview with a report to see your progress.'
                            : 'Complete interviews with reports to see your progress here.'}
                        </p>
                      </section>
                    )}
                    <div className="history-list">
                      {historySessions.map((summary) => (
                        <div className="history-row" key={summary.id}>
                          <button
                            className="history-card"
                            type="button"
                            onClick={() => openHistorySession(summary)}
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
                          </button>
                          <button
                            className="history-delete-button"
                            type="button"
                            aria-label={`Delete ${summary.role} session`}
                            title="Delete session"
                            disabled={deletingSessionId === summary.id}
                            onClick={() => deleteHistorySession(summary.id)}
                          >
                            {deletingSessionId === summary.id ? '…' : '×'}
                          </button>
                        </div>
                      ))}
                    </div>
                    {historySessions.length < historyTotal && (
                      <button
                        className="secondary-button history-load-more"
                        type="button"
                        disabled={historyLoadingMore}
                        onClick={loadMoreHistory}
                      >
                        {historyLoadingMore ? 'Loading more…' : `Load more (${historyTotal - historySessions.length} remaining)`}
                      </button>
                    )}
                  </>
                )}
              </div>
            )
          ) : session && report ? (
            <div className="report-panel">
              <div className="report-heading">
                <p className="card-kicker">YOUR INTERVIEW REPORT</p>
                <h2>A little progress<br />goes a long way.</h2>
                <p className="card-subtitle">{session.role} · {answeredCount} {answeredCount === 1 ? 'question' : 'questions'}</p>
              </div>

              {renderReportContent(
                report,
                { technicalAverage, communicationAverage },
                'studio',
                { minScore: sessionMinScore, maxScore: sessionMaxScore },
              )}

              <button className="text-button restart-button" type="button" onClick={resetInterview}>
                Set up another interview <span aria-hidden="true">↗</span>
              </button>
            </div>
          ) : session ? (
            <div className="chat-panel">
              <div className="chat-heading">
                <div>
                  <p className="card-kicker">{complete ? 'INTERVIEW COMPLETE' : 'YOUR INTERVIEW'}</p>
                  <h2>{complete ? 'That’s a wrap.' : 'Find your rhythm.'}</h2>
                  <p className="card-subtitle">{session.role} · {selectedDifficulty?.label ?? session.difficulty}</p>
                </div>
                {!complete && (
                  <div className="chat-meta">
                    <span className="question-timer" aria-label={`Time on this question: ${formattedQuestionTime}`}>
                      <span className="timer-icon" aria-hidden="true">◷</span>
                      <span aria-hidden="true">{formattedQuestionTime}</span>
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
                      if (event.key === 'Enter' && !event.shiftKey) {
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
                        <button
                          className="text-button exit-button"
                          type="button"
                          onClick={resetInterview}
                          disabled={loading || reportLoading}
                        >
                          Exit interview
                        </button>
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
