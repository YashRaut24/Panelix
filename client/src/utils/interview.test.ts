import { describe, expect, it } from 'vitest'
import { BALANCED_FOCUS, FALLBACK_RUBRICS, type SessionDetail } from '../types/interview'
import {
  computeSubScores,
  formatSessionDate,
  getFocusOptionsForRubric,
  hydrateSessionMessages,
  inferRubricId,
} from './interview'

describe('interview utils', () => {
  it('infers rubric track from role keywords', () => {
    expect(inferRubricId('Senior Frontend Engineer', FALLBACK_RUBRICS)).toBe('frontend_intern')
    expect(inferRubricId('AI Engineer', FALLBACK_RUBRICS)).toBe('ai_intern')
    expect(inferRubricId('Backend Intern', FALLBACK_RUBRICS)).toBe('backend_intern')
    expect(inferRubricId('Product Designer', FALLBACK_RUBRICS)).toBeNull()
  })

  it('builds focus options starting with Balanced interview', () => {
    const frontend = FALLBACK_RUBRICS.find((r) => r.id === 'frontend_intern')
    const options = getFocusOptionsForRubric(frontend)
    expect(options[0]).toBe(BALANCED_FOCUS)
    expect(options).toContain('HTML and accessibility')
  })

  it('computes technical and communication averages across turns', () => {
    expect(computeSubScores([])).toEqual({
      technicalAverage: null,
      communicationAverage: null,
    })

    const scores = computeSubScores([
      {
        technical_evaluation: { score: 4, missed_points: [], ideal_answer: 'A' },
        hr_evaluation: { structure_score: 3, clarity_score: 4, confidence_score: 5, feedback: 'Good' },
      },
      {
        technical_evaluation: { score: 2, missed_points: ['x'], ideal_answer: 'B' },
        hr_evaluation: { structure_score: 3, clarity_score: 3, confidence_score: 3, feedback: 'Ok' },
      },
    ])

    expect(scores.technicalAverage).toBe(3)
    expect(scores.communicationAverage).toBe(3.5)
  })

  it('hydrates stored session turns into chat messages with evaluations', () => {
    const detail: SessionDetail = {
      id: 'sess-1',
      role: 'Backend Intern',
      focus: BALANCED_FOCUS,
      difficulty: 'medium',
      max_questions: 2,
      question_count: 1,
      rubric_name: 'backend_intern',
      finished: false,
      report: null,
      transcript: [
        { role: 'interviewer', content: 'Q1?' },
        { role: 'candidate', content: 'A1' },
        { role: 'interviewer', content: 'Q2?' },
      ],
      evaluations: [
        {
          technical_evaluation: { score: 4, missed_points: [], ideal_answer: 'Ideal 1' },
          hr_evaluation: { structure_score: 4, clarity_score: 4, confidence_score: 4, feedback: 'Clear' },
          follow_up: false,
          difficulty_raised: false,
        },
      ],
    }

    const hydrated = hydrateSessionMessages(detail)
    expect(hydrated).toHaveLength(3)
    expect(hydrated[1].evaluation?.next_question).toBe('Q2?')
    expect(hydrated[1].evaluation?.report_ready).toBe(false)
  })

  it('returns null for missing or invalid dates', () => {
    expect(formatSessionDate(null)).toBeNull()
    expect(formatSessionDate('not-a-date')).toBeNull()
    expect(formatSessionDate('2026-12-01T10:00:00Z')).toBeTruthy()
  })
})
