import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { SessionSummary } from '../types/interview'
import { ProgressChart } from './ProgressChart'

function makeSummary(id: string, overallScore: number, maxScore = 5): SessionSummary {
  return {
    id,
    role: 'Backend Intern',
    difficulty: 'medium',
    question_count: 5,
    max_questions: 5,
    finished: true,
    min_score: 1,
    max_score: maxScore,
    overall_score: overallScore,
    created_at: `2026-12-0${id === 's1' ? '1' : '2'}T10:00:00Z`,
    completed_at: `2026-12-0${id === 's1' ? '1' : '2'}T10:20:00Z`,
  }
}

describe('ProgressChart', () => {
  it('shows empty guidance until at least two finished reports exist', () => {
    const { rerender } = render(<ProgressChart sessions={[]} />)
    expect(screen.getByRole('status')).toHaveTextContent(/complete interviews with reports/i)

    rerender(<ProgressChart sessions={[makeSummary('s1', 4)]} />)
    expect(screen.getByRole('status')).toHaveTextContent(/complete one more interview/i)
  })

  it('renders chart with unified scale or percentage normalization across mixed scales', () => {
    const { rerender } = render(
      <ProgressChart sessions={[makeSummary('s1', 3, 5), makeSummary('s2', 4, 5)]} />,
    )
    expect(screen.getByText('Score / 5')).toBeInTheDocument()
    expect(screen.getByRole('img', { name: /line chart of overall scores/i })).toBeInTheDocument()

    rerender(<ProgressChart sessions={[makeSummary('s1', 3, 5), makeSummary('s2', 8, 10)]} />)
    expect(screen.getByText('Score (%)')).toBeInTheDocument()
  })
})
