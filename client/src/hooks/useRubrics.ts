import { useEffect, useState } from 'react'
import { fetchRubrics } from '../api/client'
import { FALLBACK_RUBRICS, type RubricOption } from '../types/interview'

export function useRubrics() {
  const [rubrics, setRubrics] = useState<RubricOption[]>(FALLBACK_RUBRICS)

  useEffect(() => {
    let cancelled = false

    async function load() {
      try {
        const items = await fetchRubrics()
        if (!cancelled && items.length > 0) {
          setRubrics(items)
        }
      } catch {
        // Keep built-in per-rubric fallback definitions if rubric discovery is unavailable.
      }
    }

    load()
    return () => {
      cancelled = true
    }
  }, [])

  return rubrics
}
