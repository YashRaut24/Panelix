import { AxiosError, AxiosHeaders } from 'axios'
import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  getErrorMessage,
  streamAnswerSubmission,
  UnauthorizedRequestError,
} from './client'

function makeSseStream(chunks: string[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder()
  return new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) {
        controller.enqueue(encoder.encode(chunk))
      }
      controller.close()
    },
  })
}

describe('api client', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('extracts readable validation messages from Axios errors', () => {
    const axiosError = new AxiosError(
      'Unprocessable Entity',
      '422',
      undefined,
      undefined,
      {
        status: 422,
        statusText: 'Unprocessable Entity',
        headers: new AxiosHeaders(),
        config: { headers: new AxiosHeaders() },
        data: { detail: [{ msg: 'Field required.' }, { msg: 'Too short.' }] },
      },
    )

    expect(getErrorMessage(axiosError)).toBe('Field required. Too short.')
    expect(getErrorMessage(new UnauthorizedRequestError())).toBe(
      'Your session expired. Please sign in again.',
    )
  })

  it('parses evaluation, question_delta, and done SSE events', async () => {
    const sseBody = makeSseStream([
      'event: evaluation\ndata: {"technical_evaluation":{"score":4,"missed_points":[],"ideal_answer":"Good"},"hr_evaluation":{"structure_score":4,"clarity_score":4,"confidence_score":4,"feedback":"Nice"},"follow_up":false,"difficulty_raised":false}\n\n',
      'event: question_delta\ndata: {"delta":"How would "}\n\n',
      'event: question_delta\ndata: {"delta":"you scale it?"}\n\n',
      'event: done\ndata: {"technical_evaluation":{"score":4,"missed_points":[],"ideal_answer":"Good"},"hr_evaluation":{"structure_score":4,"clarity_score":4,"confidence_score":4,"feedback":"Nice"},"next_question":"How would you scale it?","report_ready":false,"follow_up":false,"difficulty_raised":false}\n\n',
    ])

    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(sseBody, { status: 200, headers: { 'Content-Type': 'text/event-stream' } }),
    )

    const onEvaluation = vi.fn()
    const deltas: string[] = []
    const onDone = vi.fn()

    await streamAnswerSubmission('sess-1', 'My answer', {
      onEvaluation,
      onQuestionDelta: (delta) => deltas.push(delta),
      onDone,
    })

    expect(onEvaluation).toHaveBeenCalledTimes(1)
    expect(deltas.join('')).toBe('How would you scale it?')
    expect(onDone).toHaveBeenCalledWith(
      expect.objectContaining({ next_question: 'How would you scale it?', report_ready: false }),
    )
  })

  it('throws UnauthorizedRequestError on 401 and errors cleanly on stream error events', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: 'Unauthorized' }), { status: 401 }),
    )

    await expect(
      streamAnswerSubmission('sess-1', 'Answer', {
        onEvaluation: vi.fn(),
        onQuestionDelta: vi.fn(),
        onDone: vi.fn(),
      }),
    ).rejects.toBeInstanceOf(UnauthorizedRequestError)

    const errorStream = makeSseStream([
      'event: error\ndata: {"detail":"Rate limit exceeded"}\n\n',
    ])
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(errorStream, { status: 200 }),
    )

    await expect(
      streamAnswerSubmission('sess-1', 'Answer', {
        onEvaluation: vi.fn(),
        onQuestionDelta: vi.fn(),
        onDone: vi.fn(),
      }),
    ).rejects.toThrow('Rate limit exceeded')
  })
})
