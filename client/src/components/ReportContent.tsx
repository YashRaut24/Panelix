import type { CoachReport } from '../types/interview'

type ReportContentProps = {
  reportData: CoachReport
  subScores: { technicalAverage: number | null; communicationAverage: number | null }
  idPrefix: string
  scale: { minScore: number; maxScore: number }
}

export function ReportContent({ reportData, subScores, idPrefix, scale }: ReportContentProps) {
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
          {reportData.strengths.map((strength, index) => (
            <li key={`${index}-${strength}`}>{strength}</li>
          ))}
        </ul>
      </section>

      <section className="report-section" aria-labelledby={`${idPrefix}-weaknesses-heading`}>
        <h3 id={`${idPrefix}-weaknesses-heading`}>Room to grow</h3>
        <ul className="report-list weaknesses-list">
          {reportData.weaknesses.map((weakness, index) => (
            <li key={`${index}-${weakness}`}>{weakness}</li>
          ))}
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
