export const BALANCED_FOCUS = 'Balanced interview'
export const HISTORY_PAGE_SIZE = 20
export const MAX_ANSWER_LENGTH = 4000

export type RubricCriterion = {
  name: string
  description: string
  weight: number
}

export type RubricOption = {
  id: string
  name: string
  min_score: number
  max_score: number
  criteria: RubricCriterion[]
}

export const FALLBACK_RUBRICS: RubricOption[] = [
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

export const difficulties = [
  { value: 'easy', label: 'Beginner', description: 'Build confidence with the basics' },
  { value: 'medium', label: 'Intermediate', description: 'Explore practical scenarios' },
  { value: 'hard', label: 'Advanced', description: 'Dig into complex trade-offs' },
] as const

export type Difficulty = (typeof difficulties)[number]['value']

export type AnswerEvaluation = {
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

export type ChatMessage = {
  role: 'interviewer' | 'candidate'
  content: string
  evaluation?: AnswerEvaluation
}

export type Session = {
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

export type CoachReport = {
  overall_score: number
  strengths: string[]
  weaknesses: string[]
  ideal_answers: { question: string; answer: string }[]
  seven_day_plan: { day: number; focus: string; action: string }[]
}

export type SessionSummary = {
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

export type TurnEvaluation = {
  technical_evaluation: AnswerEvaluation['technical_evaluation']
  hr_evaluation: AnswerEvaluation['hr_evaluation']
  follow_up: boolean
  difficulty_raised: boolean
}

export type SessionDetail = Session & {
  rubric_name: string
  finished: boolean
  report: CoachReport | null
  evaluations: TurnEvaluation[]
  created_at?: string | null
  updated_at?: string | null
  completed_at?: string | null
}

export type UserAccount = {
  id: string
  name: string
  email: string
  created_at: string
}
