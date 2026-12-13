import {
  BALANCED_FOCUS,
  type AnswerEvaluation,
  type ChatMessage,
  type RubricOption,
  type SessionDetail,
} from '../types/interview'

export function inferRubricId(role: string, rubrics: RubricOption[]): string | null {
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

export function getFocusOptionsForRubric(rubric: RubricOption | undefined): string[] {
  return [BALANCED_FOCUS, ...(rubric?.criteria.map((criterion) => criterion.name) ?? [])]
}

export function formatSessionDate(iso?: string | null): string | null {
  if (!iso) return null
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return null
  return date.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}

export function computeSubScores(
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

export function hydrateSessionMessages(detail: SessionDetail): ChatMessage[] {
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
