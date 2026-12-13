import axios from 'axios'
import type {
  AnswerEvaluation,
  CoachReport,
  Difficulty,
  RubricOption,
  Session,
  SessionDetail,
  SessionSummary,
  UserAccount,
} from '../types/interview'

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL ?? '').trim().replace(/\/+$/, '')

axios.defaults.baseURL = API_BASE_URL
axios.defaults.withCredentials = true

let accessToken: string | null = null

export function apiUrl(path: string): string {
  return `${API_BASE_URL}${path}`
}

export function setAuthToken(token: string | null) {
  accessToken = token
  if (token) {
    axios.defaults.headers.common.Authorization = `Bearer ${token}`
  } else {
    delete axios.defaults.headers.common.Authorization
  }
}

export function isUnauthorizedError(error: unknown): boolean {
  return axios.isAxiosError(error) && error.response?.status === 401
}

export class UnauthorizedRequestError extends Error {
  constructor(message = 'Your session expired. Please sign in again.') {
    super(message)
    this.name = 'UnauthorizedRequestError'
  }
}

export function getErrorMessage(error: unknown): string {
  if (error instanceof UnauthorizedRequestError) {
    return error.message
  }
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
  if (error instanceof Error && error.message) {
    return error.message
  }
  return 'Something went wrong. Please try again.'
}

export async function fetchCurrentUser(): Promise<UserAccount> {
  const response = await axios.get<UserAccount>('/api/auth/me')
  return response.data
}

export async function submitAuthRequest(
  mode: 'login' | 'register',
  payload: { name?: string; email: string; password: string },
): Promise<{ user: UserAccount; access_token?: string }> {
  const endpoint = mode === 'register' ? '/api/auth/register' : '/api/auth/login'
  const body = mode === 'register'
    ? { name: payload.name ?? '', email: payload.email, password: payload.password }
    : { email: payload.email, password: payload.password }
  const response = await axios.post<{ user: UserAccount; access_token?: string }>(endpoint, body)
  return response.data
}

export async function logoutRequest(): Promise<void> {
  await axios.post('/api/auth/logout')
}

export async function fetchRubrics(): Promise<RubricOption[]> {
  const response = await axios.get<RubricOption[]>('/api/rubrics')
  return response.data
}

export async function createSessionRequest(payload: {
  role: string
  difficulty: Difficulty
  max_questions: number
  focus: string
  rubric_name: string
}): Promise<Session> {
  const response = await axios.post<Session>('/api/sessions', payload)
  return response.data
}

export async function fetchSessionDetail(sessionId: string): Promise<SessionDetail> {
  const response = await axios.get<SessionDetail>(`/api/sessions/${sessionId}`)
  return response.data
}

export async function finishSessionRequest(
  sessionId: string,
): Promise<{ id: string; report: CoachReport }> {
  const response = await axios.post<{ id: string; report: CoachReport }>(
    `/api/sessions/${sessionId}/finish`,
  )
  return response.data
}

export async function fetchSessionsPage(
  limit: number,
  offset: number,
): Promise<{ items: SessionSummary[]; total: number }> {
  const response = await axios.get<SessionSummary[]>('/api/sessions', {
    params: { limit, offset },
  })
  const totalHeader = Number(response.headers['x-total-count'])
  return {
    items: response.data,
    total: Number.isFinite(totalHeader) ? totalHeader : response.data.length,
  }
}

export async function deleteSessionRequest(sessionId: string): Promise<void> {
  await axios.delete(`/api/sessions/${sessionId}`)
}

export type StreamAnswerHandlers = {
  onEvaluation: (evaluation: AnswerEvaluation) => void
  onQuestionDelta: (delta: string) => void
  onDone: (evaluation: AnswerEvaluation) => void
}

export async function streamAnswerSubmission(
  sessionId: string,
  answer: string,
  handlers: StreamAnswerHandlers,
): Promise<void> {
  const streamHeaders: Record<string, string> = {
    'Content-Type': 'application/json',
  }
  if (accessToken) {
    streamHeaders.Authorization = `Bearer ${accessToken}`
  }

  const response = await fetch(apiUrl(`/api/sessions/${sessionId}/answer/stream`), {
    method: 'POST',
    credentials: 'include',
    headers: streamHeaders,
    body: JSON.stringify({ answer }),
  })

  if (!response.ok) {
    if (response.status === 401) {
      throw new UnauthorizedRequestError()
    }
    let detail = 'Your request could not be completed. Please try again.'
    try {
      const payload = (await response.json()) as { detail?: unknown }
      if (typeof payload.detail === 'string') {
        detail = payload.detail
      } else if (Array.isArray(payload.detail)) {
        const messagesList = payload.detail
          .map((item) => (
            typeof item === 'object' && item !== null && 'msg' in item && typeof item.msg === 'string'
              ? item.msg
              : ''
          ))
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
  let finished = false

  while (true) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n')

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
        handlers.onEvaluation({
          technical_evaluation: parsed.technical_evaluation as AnswerEvaluation['technical_evaluation'],
          hr_evaluation: parsed.hr_evaluation as AnswerEvaluation['hr_evaluation'],
          next_question: null,
          report_ready: false,
          follow_up: Boolean(parsed.follow_up),
          difficulty_raised: Boolean(parsed.difficulty_raised),
        })
      } else if (eventName === 'question_delta') {
        const delta = typeof parsed.delta === 'string' ? parsed.delta : ''
        if (delta) {
          handlers.onQuestionDelta(delta)
        }
      } else if (eventName === 'done') {
        handlers.onDone(parsed as unknown as AnswerEvaluation)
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
}
