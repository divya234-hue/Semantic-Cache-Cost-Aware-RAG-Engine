import { useState } from 'react'
import type { ActivityItem } from '../types'

/** Session-only activity feed; there is no activity API. */
export function useActivity() {
  const [activity, setActivity] = useState<ActivityItem[]>([])

  function recordActivity(title: string, detail: string, icon: ActivityItem['icon']) {
    setActivity((current) => [
      { id: crypto.randomUUID(), title, detail, time: new Date(), icon },
      ...current,
    ].slice(0, 6))
  }

  return { activity, recordActivity }
}
