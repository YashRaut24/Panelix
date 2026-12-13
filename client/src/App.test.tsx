import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from './api/client'
import App from './App'
import { BALANCED_FOCUS, FALLBACK_RUBRICS, type SessionDetail, type SessionSummary, type UserAccount } from './types/interview'

vi.mock('./components/ProgressChart', () => ({
  ProgressChart: ({ sessions }: { sessions: SessionSummary[] }) => (
    <div data-testid="progress-chart-stub">Chart sessions: {sessions.length}</div>
  ),
}))

vi.mock('./api/client', async (importOriginal) => {
  const actual = await importOriginal<typeof import('./api/client')>()
  return {
    ...actual,
    fetchCurrentUser: vi.fn(),
    submitAuthRequest: vi.fn(),
    logoutRequest: vi.fn(),
    fetchRubrics: vi.fn(),
    createSessionRequest: vi.fn(),
    fetchSessionDetail: vi.fn(),
    finishSessionRequest: vi.fn(),
    fetchSessionsPage: vi.fn(),
    deleteSessionRequest: vi.fn(),
    streamAnswerSubmission: vi.fn(),
  }
})

const testUser: UserAccount = {
  id: 'user-1',
  name: 'Alex Rivera',
  email: 'alex@example.com',
  created_at: '2026-12-01T10:00:00Z',
}

function renderApp(initialEntries: string[] = ['/']) {
  return render(
    <MemoryRouter initialEntries={initialEntries}>
      <App />
    </MemoryRouter>,
  )
}

describe('Terravyn App routing and interview flows', () => {
  beforeEach(() => {
    vi.mocked(api.fetchRubrics).mockResolvedValue(FALLBACK_RUBRICS)
    vi.mocked(api.logoutRequest).mockResolvedValue(undefined)
  })

  it('redirects unauthenticated /history visit to /login and returns after sign-in', async () => {
    vi.mocked(api.fetchCurrentUser).mockRejectedValue(new Error('Unauthorized'))
    vi.mocked(api.submitAuthRequest).mockResolvedValue({ user: testUser })
    vi.mocked(api.fetchSessionsPage).mockResolvedValue({ items: [], total: 0 })

    renderApp(['/history'])

    expect(await screen.findByRole('heading', { name: /sign in to terravyn/i })).toBeInTheDocument()

    const user = userEvent.setup()
    await user.type(screen.getByLabelText(/email address/i), 'alex@example.com')
    await user.type(screen.getByLabelText(/password/i), 'password123')
    await user.click(screen.getByRole('button', { name: /sign in/i }))

    expect(await screen.findByRole('heading', { name: /past sessions/i })).toBeInTheDocument()
  })

  it('creates an interview, respects IME Enter composition, streams answers, and finishes to report', async () => {
    vi.mocked(api.fetchCurrentUser).mockResolvedValue(testUser)
    vi.mocked(api.createSessionRequest).mockResolvedValue({
      id: 'sess-42',
      role: 'Frontend Intern',
      focus: 'HTML and accessibility',
      difficulty: 'medium',
      max_questions: 5,
      question_count: 0,
      min_score: 1,
      max_score: 5,
      transcript: [{ role: 'interviewer', content: 'Explain semantic landmarks in HTML.' }],
    })
    vi.mocked(api.streamAnswerSubmission).mockImplementation(async (_id, _ans, handlers) => {
      handlers.onEvaluation({
        technical_evaluation: {
          score: 4,
          missed_points: ['Mention nav landmark', 'Mention nav landmark'],
          ideal_answer: 'Use header, nav, main, and footer landmarks.',
        },
        hr_evaluation: {
          structure_score: 4,
          clarity_score: 4,
          confidence_score: 4,
          feedback: 'Clear structure.',
        },
        next_question: null,
        report_ready: false,
        follow_up: false,
        difficulty_raised: false,
      })
      handlers.onQuestionDelta('How do ARIA live regions work?')
      handlers.onDone({
        technical_evaluation: {
          score: 4,
          missed_points: ['Mention nav landmark', 'Mention nav landmark'],
          ideal_answer: 'Use header, nav, main, and footer landmarks.',
        },
        hr_evaluation: {
          structure_score: 4,
          clarity_score: 4,
          confidence_score: 4,
          feedback: 'Clear structure.',
        },
        next_question: 'How do ARIA live regions work?',
        report_ready: false,
        follow_up: false,
        difficulty_raised: false,
      })
    })
    vi.mocked(api.finishSessionRequest).mockResolvedValue({
      id: 'sess-42',
      report: {
        overall_score: 4,
        strengths: ['Clear explanations', 'Clear explanations'],
        weaknesses: ['Give concrete metrics'],
        ideal_answers: [
          {
            question: 'Explain semantic landmarks in HTML.',
            answer: 'Use header, nav, main, and footer.',
          },
        ],
        seven_day_plan: Array.from({ length: 7 }, (_, index) => ({
          day: index + 1,
          focus: `Day ${index + 1} focus`,
          action: `Day ${index + 1} action`,
        })),
      },
    })

    renderApp(['/'])

    const user = userEvent.setup()
    const roleInput = await screen.findByLabelText(/the role you’re exploring/i)
    await user.clear(roleInput)
    await user.type(roleInput, 'Frontend Intern')

    await user.selectOptions(
      screen.getByLabelText(/what would you like to focus on/i),
      'HTML and accessibility',
    )
    await user.click(screen.getByRole('button', { name: /begin your interview/i }))

    expect(await screen.findByText('Explain semantic landmarks in HTML.')).toBeInTheDocument()

    const stepNav = screen.getByLabelText('Interview steps')
    const step2 = stepNav.querySelectorAll('.step-item')[1]
    const step3 = stepNav.querySelectorAll('.step-item')[2]
    expect(step2).toHaveAttribute('aria-current', 'step')
    expect(step3).not.toHaveAttribute('aria-current', 'step')

    const answerBox = screen.getByLabelText(/your answer/i)
    await user.type(answerBox, 'Landmarks define page regions.')

    // Pressing Enter while IME is composing must NOT submit
    fireEvent.keyDown(answerBox, {
      key: 'Enter',
      code: 'Enter',
      isComposing: true,
      keyCode: 229,
    })
    expect(api.streamAnswerSubmission).not.toHaveBeenCalled()

    // Normal Enter submits
    fireEvent.keyDown(answerBox, { key: 'Enter', code: 'Enter' })

    expect(await screen.findByText('How do ARIA live regions work?')).toBeInTheDocument()
    expect(screen.getAllByText('Mention nav landmark')).toHaveLength(2)

    await user.click(screen.getByRole('button', { name: /end & get report/i }))

    expect(await screen.findByRole('heading', { name: /your scores/i })).toBeInTheDocument()
    expect(screen.getAllByText('Clear explanations')).toHaveLength(2)

    // Step 03 active, Step 02 no longer active on Report view
    expect(step2).not.toHaveClass('active')
    expect(step2).not.toHaveAttribute('aria-current', 'step')
    expect(step3).toHaveClass('active')
    expect(step3).toHaveAttribute('aria-current', 'step')
  })

  it('redirects legacy ?session= URLs directly to the session report when finished', async () => {
    vi.mocked(api.fetchCurrentUser).mockResolvedValue(testUser)
    vi.mocked(api.fetchSessionDetail).mockResolvedValue({
      id: 'sess-old',
      role: 'Backend Intern',
      focus: BALANCED_FOCUS,
      difficulty: 'medium',
      max_questions: 5,
      question_count: 3,
      rubric_name: 'backend_intern',
      finished: true,
      min_score: 1,
      max_score: 5,
      transcript: [{ role: 'interviewer', content: 'Q1?' }],
      evaluations: [],
      report: {
        overall_score: 4,
        strengths: ['Strong API design'],
        weaknesses: ['Expand on caching'],
        ideal_answers: [{ question: 'Q1?', answer: 'Ideal answer' }],
        seven_day_plan: Array.from({ length: 7 }, (_, i) => ({
          day: i + 1,
          focus: `Focus ${i + 1}`,
          action: `Action ${i + 1}`,
        })),
      },
    })

    renderApp(['/?session=sess-old'])
    expect(await screen.findByText('YOUR INTERVIEW REPORT')).toBeInTheDocument()
  })

  it('navigates History reports, paginates with Load more, and deletes sessions', async () => {
    vi.mocked(api.fetchCurrentUser).mockResolvedValue(testUser)
    const finishedSummary: SessionSummary = {
      id: 'sess-old',
      role: 'Backend Intern',
      difficulty: 'medium',
      question_count: 3,
      max_questions: 5,
      finished: true,
      min_score: 1,
      max_score: 5,
      overall_score: 4,
      created_at: '2026-12-01T10:00:00Z',
      completed_at: '2026-12-01T10:15:00Z',
    }
    const detail: SessionDetail = {
      id: 'sess-old',
      role: 'Backend Intern',
      focus: BALANCED_FOCUS,
      difficulty: 'medium',
      max_questions: 5,
      question_count: 3,
      rubric_name: 'backend_intern',
      finished: true,
      min_score: 1,
      max_score: 5,
      transcript: [{ role: 'interviewer', content: 'Q1?' }],
      evaluations: [],
      report: {
        overall_score: 4,
        strengths: ['Strong API design'],
        weaknesses: ['Expand on caching'],
        ideal_answers: [{ question: 'Q1?', answer: 'Ideal answer' }],
        seven_day_plan: Array.from({ length: 7 }, (_, i) => ({
          day: i + 1,
          focus: `Focus ${i + 1}`,
          action: `Action ${i + 1}`,
        })),
      },
    }

    vi.mocked(api.fetchSessionsPage)
      .mockResolvedValueOnce({ items: [finishedSummary], total: 2 })
      .mockResolvedValueOnce({
        items: [{ ...finishedSummary, id: 'sess-older', role: 'AI Intern', finished: false }],
        total: 2,
      })
      .mockResolvedValueOnce({
        items: [
          finishedSummary,
          { ...finishedSummary, id: 'sess-older', role: 'AI Intern', finished: false },
        ],
        total: 2,
      })
    vi.mocked(api.fetchSessionDetail).mockResolvedValue(detail)
    vi.mocked(api.deleteSessionRequest).mockResolvedValue(undefined)

    renderApp(['/history'])

    expect(await screen.findByText('Backend Intern')).toBeInTheDocument()
    const user = userEvent.setup()

    await user.click(screen.getByRole('button', { name: /load more \(1 remaining\)/i }))
    expect(await screen.findByText('AI Intern')).toBeInTheDocument()

    await user.click(screen.getByRole('link', { name: /backend intern/i }))
    expect(await screen.findByText('PAST SESSION REPORT')).toBeInTheDocument()
    await user.click(screen.getByRole('link', { name: /back to history/i }))

    expect(await screen.findByRole('heading', { name: /past sessions/i })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /delete backend intern session/i }))

    await waitFor(() => {
      expect(screen.queryByText('Backend Intern')).not.toBeInTheDocument()
      expect(screen.getByText('AI Intern')).toBeInTheDocument()
    })

    await user.click(screen.getByRole('button', { name: /delete ai intern session/i }))
    await waitFor(() => {
      expect(screen.getByText(/no sessions yet/i)).toBeInTheDocument()
    })
  })
})
