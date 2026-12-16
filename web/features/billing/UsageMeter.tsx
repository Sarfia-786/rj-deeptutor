'use client'

import Link from 'next/link'
import { useState, useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { requestJson } from '@/shared/api/client'
import { upgradeEvent, usageChangedEvent } from './events'

type Meter = { used: number; limit: number | null }
type Usage = {
  effective_tier: string
  reset_at: string
  turns: Meter
  knowledge_bases: Meter
  pro_exports: Meter
}

function validMeter(meter: Meter) {
  return (
    Number.isSafeInteger(meter?.used) &&
    meter.used >= 0 &&
    (meter.limit === null || (Number.isSafeInteger(meter.limit) && meter.limit >= 0))
  )
}

export function useUsage() {
  const [usage, setUsage] = useState<Usage | null>(null)
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    const controller = new AbortController()
    let running = false
    async function refresh() {
      if (running || document.hidden) return
      running = true
      try {
        const data = await requestJson<Usage>('/api/billing/usage', { signal: controller.signal })
        // A partial response must never take down every page with a sidebar.
        // Keep the last good reading until the next successful refresh.
        if (!validMeter(data?.turns)) throw new Error('Invalid usage response')
        if (!controller.signal.aborted) {
          setUsage(data)
          setFailed(false)
        }
      } catch {
        if (!controller.signal.aborted) setFailed(true)
      } finally {
        running = false
      }
    }
    void refresh()
    const timer = window.setInterval(refresh, 30000)
    window.addEventListener('focus', refresh)
    window.addEventListener(upgradeEvent, refresh)
    window.addEventListener(usageChangedEvent, refresh)
    document.addEventListener('visibilitychange', refresh)
    return () => {
      controller.abort()
      window.clearInterval(timer)
      window.removeEventListener('focus', refresh)
      window.removeEventListener(upgradeEvent, refresh)
      window.removeEventListener(usageChangedEvent, refresh)
      document.removeEventListener('visibilitychange', refresh)
    }
  }, [])
  return { usage, failed }
}

export function UsageMeter({ label, meter }: { label: string; meter: Meter }) {
  const { t } = useTranslation()
  if (!validMeter(meter)) return null
  return (
    <div className="grid gap-1">
      <div className="flex justify-between gap-3 text-sm">
        <span>{label}</span>
        <span className="tabular-nums">
          {meter.used} / {meter.limit ?? t('Unlimited')}
        </span>
      </div>
      {meter.limit !== null && meter.limit > 0 && (
        <progress
          aria-label={label}
          className="h-1.5 w-full accent-current"
          value={Math.min(meter.used, meter.limit)}
          max={meter.limit}
        />
      )}
    </div>
  )
}

export function SidebarUsage() {
  const { usage } = useUsage()
  const { t } = useTranslation()
  if (!usage) return null
  return (
    <Link
      prefetch={false}
      href="/settings/billing"
      className="mx-3 my-2 block rounded-md px-2 py-1 text-[var(--muted-foreground)] hover:bg-[var(--accent)]"
    >
      <UsageMeter label={t('Daily turns')} meter={usage.turns} />
    </Link>
  )
}
