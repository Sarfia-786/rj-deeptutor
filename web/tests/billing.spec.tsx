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
  render(<><button>Continue tutoring</button><UpgradeDialog /></>)
  const trigger = screen.getByRole('button', { name: 'Continue tutoring' })
  trigger.focus()
  expect(screen.queryByRole('dialog')).toBeNull()
  expect(requestJson).not.toHaveBeenCalled()
  fireEvent(window, new CustomEvent(upgradeEvent, { detail: 'quota_exceeded' }))
  const dialog = await screen.findByRole('dialog', { name: 'Plan limit reached' })
  expect(await within(dialog).findByRole('table')).toHaveTextContent('Free')
  await waitFor(() => expect(dialog).toContainElement(document.activeElement as HTMLElement))
  fireEvent.keyDown(dialog, { key: 'Escape' })
  expect(screen.queryByRole('dialog')).toBeNull()
  expect(trigger).toHaveFocus()
  fireEvent(window, new CustomEvent(upgradeEvent, { detail: 'plan_upgrade_required' }))
  expect(await screen.findByRole('dialog', { name: 'Upgrade your plan' })).toBeVisible()
})

it('links the sidebar meter to billing and shows the current daily allowance', async () => {
  vi.mocked(requestJson).mockResolvedValue({ turns: { used: 3, limit: 5 } })
  render(<SidebarUsage />)
  expect(await screen.findByRole('link')).toHaveAttribute('href', '/settings/billing')
  expect(screen.getByRole('progressbar', { name: 'Daily turns' })).toHaveAttribute('value', '3')
})

it('survives an empty usage response and recovers on the next refresh', async () => {
  vi.mocked(requestJson).mockReset()
    .mockResolvedValueOnce({})
    .mockResolvedValueOnce({ turns: { used: 4, limit: 25 } })
    .mockResolvedValueOnce({ turns: { used: -1, limit: 25 } })
  render(<SidebarUsage />)
  await waitFor(() => expect(requestJson).toHaveBeenCalledTimes(1))
  expect(screen.queryByRole('link')).toBeNull()
  fireEvent.focus(window)
  expect(await screen.findByRole('progressbar')).toHaveAttribute('value', '4')
  fireEvent.focus(window)
  await waitFor(() => expect(requestJson).toHaveBeenCalledTimes(3))
  expect(screen.getByRole('progressbar')).toHaveAttribute('value', '4')
})

it('offers a retry when the billing catalog and account data are missing', async () => {
  vi.mocked(requestJson).mockReset().mockResolvedValue({})
  render(<BillingPanel />)
  expect(await screen.findByText('Unable to load billing details.')).toBeVisible()
  expect(screen.getByRole('button', { name: 'Retry' })).toBeVisible()
  expect(screen.queryByRole('table')).toBeNull()
})
