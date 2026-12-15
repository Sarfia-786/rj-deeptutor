'use client'

import Link from 'next/link'
import { useState, useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { requestJson } from '@/shared/api/client'
import { PersonalProviders } from './PersonalProviders'
import { ReferralRewards } from './ReferralRewards'
import { upgradeEvent, usageChangedEvent } from './events'

type Meter = { used: number; limit: number | null }
type Usage = {
  effective_tier: string
  reset_at: string
  turns: Meter
  knowledge_bases: Meter
  pro_exports: Meter
}
type Plan = {
  tier: string
  display_name: string
  monthly_price_usd: number
  daily_turn_limit: number
  max_knowledge_bases: number
  max_team_seats: number
}
type Account = { plan: { source: string; metadata: { stripe_customer?: string } } }

function useUsage() {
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

function UsageMeter({ label, meter }: { label: string; meter: Meter }) {
  const { t } = useTranslation()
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

export default function BillingPanel() {
  const { t, i18n } = useTranslation()
  const { usage, failed } = useUsage()
  const [plans, setPlans] = useState<Plan[]>([])
  const [account, setAccount] = useState<Account | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    setError('')
    Promise.all([
      requestJson<{ plans: Plan[] }>('/api/billing/plans', { signal: controller.signal }),
      requestJson<Account>('/api/billing/me', { signal: controller.signal }),
    ])
      .then(([catalog, me]) => {
        if (!controller.signal.aborted) {
          setPlans(catalog.plans)
          setAccount(me)
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) setError('Unable to load billing details.')
      })
    return () => controller.abort()
  }, [attempt])
  async function redirect(tier?: string) {
    setBusy(true)
    setError('')
    try {
      const result = await requestJson<{ url: string }>(
        tier ? '/api/billing/checkout' : '/api/billing/portal',
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          ...(tier ? { body: JSON.stringify({ tier }) } : {}),
        }
      )
      const url = new URL(result.url)
      if (url.protocol !== 'https:') throw new Error('Invalid billing URL')
      window.location.assign(url.href)
    } catch {
      setError('Unable to open billing. Please try again.')
      setBusy(false)
    }
  }
  const managesStripe = Boolean(account?.plan.metadata.stripe_customer)
  const activeStripe =
    managesStripe && account?.plan.source === 'stripe' && usage?.effective_tier !== 'free'
  const currentPlan = plans.find(plan => plan.tier === usage?.effective_tier)
  return (
    <section className="space-y-6">
      {(error || failed) && (
        <div role="alert">
          {t(error || 'Unable to load usage.')}{' '}
          <button
            className="underline"
            onClick={() => {
              setAttempt(x => x + 1)
              window.dispatchEvent(new Event('focus'))
            }}
          >
            {t('Retry')}
          </button>
        </div>
      )}
      {usage && (
        <div className="space-y-3 rounded-xl border border-[var(--border)] p-4">
          <h2 className="font-semibold">
            {t('Current plan')} ·{' '}
            {plans.find(p => p.tier === usage.effective_tier)?.display_name ?? usage.effective_tier}
          </h2>
          <UsageMeter label={t('Daily turns')} meter={usage.turns} />
          <UsageMeter label={t('Knowledge bases')} meter={usage.knowledge_bases} />
          <UsageMeter label={t('Daily Pro exports')} meter={usage.pro_exports} />
          <p className="text-xs text-[var(--muted-foreground)]">
            {t('Daily usage resets at')} {new Date(usage.reset_at).toLocaleString(i18n.language)}
          </p>
        </div>
      )}
      {!plans.length && !error && <p role="status">{t('Loading plans…')}</p>}
      {plans.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <caption className="mb-2 text-left font-semibold">{t('Compare plans')}</caption>
            <thead>
              <tr>
                {['Plan', 'Monthly price', 'Daily turns', 'Knowledge bases', 'Seats'].map(label => (
                  <th key={label} scope="col" className="p-2">
                    {t(label)}
                  </th>
                ))}
                <th scope="col">
                  <span className="sr-only">{t('Actions')}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {plans.map(p => (
                <tr className="border-t border-[var(--border)]" key={p.tier}>
                  <th scope="row" className="p-2">
                    {p.display_name}
                  </th>
                  <td className="p-2">
                    {new Intl.NumberFormat(i18n.language, {
                      style: 'currency',
                      currency: 'USD',
                      maximumFractionDigits: 0,
                    }).format(p.monthly_price_usd)}
                  </td>
                  <td className="p-2">{p.daily_turn_limit}</td>
                  <td className="p-2">{p.max_knowledge_bases}</td>
                  <td className="p-2">{p.max_team_seats}</td>
                  <td className="p-2">
                    {p.tier !== 'free' &&
                      usage &&
                      !activeStripe &&
                      currentPlan &&
                      p.monthly_price_usd > currentPlan.monthly_price_usd && (
                        <button
                          disabled={busy}
                          className="rounded-md border border-[var(--border)] px-3 py-1"
                          onClick={() => void redirect(p.tier)}
                        >
                          {t('Choose')} {p.display_name}
                        </button>
                      )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <ReferralRewards />
      <PersonalProviders />
      {managesStripe && (
        <button
          className="rounded-md border border-[var(--border)] px-3 py-2"
          disabled={busy}
          onClick={() => void redirect()}
        >
          {t('Manage subscription')}
        </button>
      )}
    </section>
  )
}
