import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import type { SessionSummary } from '../types/interview'

export function ProgressChart({ sessions }: { sessions: SessionSummary[] }) {
  const scoredSessions = [...sessions]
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

  const distinctMaxScores = new Set(scoredSessions.map((summary) => summary.max_score ?? 5))
  const hasMixedScales = distinctMaxScores.size > 1
  const chartMaxScore = hasMixedScales ? 100 : (scoredSessions[0]?.max_score ?? 5)
  const chartScaleLabel = hasMixedScales ? 'Score (%)' : `Score / ${chartMaxScore}`
  const chartTicks = chartMaxScore <= 10
    ? Array.from({ length: chartMaxScore + 1 }, (_, index) => index)
    : undefined

  const progressData = scoredSessions.map((summary, index) => {
    const itemMax = summary.max_score ?? 5
    return {
      session: `S${index + 1}`,
      score: hasMixedScales
        ? Math.round((summary.overall_score / itemMax) * 100)
        : summary.overall_score,
      role: summary.role,
    }
  })

  if (progressData.length < 2) {
    return (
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
    )
  }

  return (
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
  )
}
