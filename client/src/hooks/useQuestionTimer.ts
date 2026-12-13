import { useCallback, useEffect, useRef, useState } from 'react'

export function useQuestionTimer(active: boolean) {
  const [elapsedSeconds, setElapsedSeconds] = useState(0)
  const startedAtRef = useRef<number | null>(null)
  const elapsedBaseRef = useRef(0)

  useEffect(() => {
    if (!active) return

    if (startedAtRef.current === null) {
      startedAtRef.current = Date.now()
    }

    const intervalId = window.setInterval(() => {
      const startedAt = startedAtRef.current
      if (startedAt !== null) {
        setElapsedSeconds(
          elapsedBaseRef.current + Math.floor((Date.now() - startedAt) / 1000),
        )
      }
    }, 1000)

    return () => window.clearInterval(intervalId)
  }, [active])

  const startTimer = useCallback(() => {
    elapsedBaseRef.current = 0
    startedAtRef.current = Date.now()
    setElapsedSeconds(0)
  }, [])

  const pauseTimer = useCallback(() => {
    const startedAt = startedAtRef.current
    if (startedAt === null) return

    elapsedBaseRef.current += Math.floor((Date.now() - startedAt) / 1000)
    startedAtRef.current = null
    setElapsedSeconds(elapsedBaseRef.current)
  }, [])

  const resumeTimer = useCallback(() => {
    if (startedAtRef.current === null) {
      startedAtRef.current = Date.now()
    }
  }, [])

  const resetTimer = useCallback(() => {
    elapsedBaseRef.current = 0
    startedAtRef.current = null
    setElapsedSeconds(0)
  }, [])

  const formattedTime = [
    Math.floor(elapsedSeconds / 60),
    elapsedSeconds % 60,
  ].map((part) => String(part).padStart(2, '0')).join(':')

  return {
    elapsedSeconds,
    formattedTime,
    startTimer,
    pauseTimer,
    resumeTimer,
    resetTimer,
  }
}
