import React from 'react'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import BillingPanel from '@/features/billing/BillingPanel'
import { SidebarUsage } from '@/features/billing/UsageMeter'
import UpgradeDialog from '@/features/billing/UpgradeDialog'
import { observeBillingResponses, upgradeEvent, upgradeReason } from '@/features/billing/events'
import { requestJson } from '@/shared/api/client'

vi.mock('@/shared/api/client', () => ({ requestJson: vi.fn() }))
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (v: string) => v, i18n: { language: 'en' } }),
}))
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

it('shows the server catalog, seat limits, usage and selected checkout tier', async () => {
  const usage = {
    effective_tier: 'free',
    reset_at: '2027-01-01T00:00:00Z',
    turns: { used: 2, limit: 3 },
    knowledge_bases: { used: 0, limit: 2 },
    pro_exports: { used: 0, limit: 0 },
  }
  const plans = ['free', 'pro', 'team'].map((tier, i) => ({
    tier,
    display_name: tier.toUpperCase(),
    monthly_price_usd: i * 20,
    daily_turn_limit: 3,
    max_knowledge_bases: 2,
    max_team_seats: i + 1,
  }))
  vi.mocked(requestJson).mockImplementation(async url => {
    if (url === '/api/billing/usage') return usage
    if (url === '/api/billing/plans') return { plans }
    if (url === '/api/billing/me') return { plan: { source: 'default', metadata: {} } }
    throw new Error('offline')
  })
  render(<BillingPanel />)
  const table = await screen.findByRole('table')
  expect(within(table).getByText('$40')).toBeTruthy()
  expect(screen.getByRole('progressbar', { name: 'Daily turns' })).toHaveAttribute('value', '2')
  fireEvent.click(screen.getByRole('button', { name: 'Choose TEAM' }))
  await waitFor(() =>
    expect(requestJson).toHaveBeenCalledWith(
      '/api/billing/checkout',
      expect.objectContaining({ method: 'POST', body: JSON.stringify({ tier: 'team' }) })
    )
  )
  expect(await screen.findByRole('alert')).toHaveTextContent('Unable to open billing')
})

it('observes only billing errors, leaving the original response readable', async () => {
  expect(upgradeReason(429, { code: 'rate_limited' })).toBeNull()
  const raw = { detail: { code: 'quota_exceeded' } }
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => Response.json(raw, { status: 429 }))
  )
  const handler = vi.fn()
  window.addEventListener(upgradeEvent, handler)
  const restore = observeBillingResponses()
  try {
    const response = await window.fetch('/api/sessions/turns')
    expect(await response.json()).toEqual(raw)
    await waitFor(() => expect(handler).toHaveBeenCalledTimes(1))
    await window.fetch('https://external.example/api/sessions')
    expect(handler).toHaveBeenCalledTimes(1)
  } finally {
    restore()
    window.removeEventListener(upgradeEvent, handler)
  }
})

it('loads the upgrade panel only after a quota event and closes on Escape', async () => {
  vi.mocked(requestJson).mockReset().mockImplementation(async url => {
    if (url === '/api/billing/plans') {
      return { plans: [{ tier: 'free', display_name: 'Free', monthly_price_usd: 0 }] }
    }
    if (url === '/api/billing/me') return { plan: { source: 'default', metadata: {} } }
    throw new Error('offline')
  })
  render(<UpgradeDialog />)
  expect(requestJson).not.toHaveBeenCalled()
  fireEvent(window, new CustomEvent(upgradeEvent, { detail: 'quota_exceeded' }))
  const dialog = screen.getByRole('dialog', { name: 'Plan limit reached' })
  expect(await within(dialog).findByRole('table')).toHaveTextContent('Free')
  fireEvent.keyDown(dialog, { key: 'Escape' })
  expect(screen.queryByRole('dialog')).toBeNull()
})

it('links the sidebar meter to billing and shows the current daily allowance', async () => {
  vi.mocked(requestJson).mockResolvedValue({ turns: { used: 3, limit: 5 } })
  render(<SidebarUsage />)
  expect(await screen.findByRole('link')).toHaveAttribute('href', '/settings/billing')
  expect(screen.getByRole('progressbar', { name: 'Daily turns' })).toHaveAttribute('value', '3')
})
