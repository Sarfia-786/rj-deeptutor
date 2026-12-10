import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { ReferralRewards } from '@/features/billing/ReferralRewards'
import { usageChangedEvent } from '@/features/billing/events'
import { useAuthStatus } from '@/hooks/useAuthStatus'
import { requestJson } from '@/shared/api/client'

vi.mock('@/shared/api/client', () => ({ requestJson: vi.fn() }))
vi.mock('@/hooks/useAuthStatus', () => ({ useAuthStatus: vi.fn() }))
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string) => key, i18n: { language: 'en' } }),
}))

const signedIn = {
  userId: 'student',
  enabled: true,
  authenticated: true,
  loading: false,
  statusAvailable: true,
  isAdmin: false,
  learningPolicy: null,
}
const summary = {
  code: 'MY-CODE',
  reward_turns: 5,
  successful_referrals: 0,
  can_redeem: true,
  redemption: null,
}

beforeEach(() => {
  vi.mocked(useAuthStatus).mockReturnValue(signedIn)
})
afterEach(() => {
  cleanup()
  vi.resetAllMocks()
})

it('shows a receipt and refreshes quota after successfully redeeming a code', async () => {
  const receipt = { reward_turns: 5, reset_at: '2027-01-01T00:00:00Z' }
  vi.mocked(requestJson)
    .mockResolvedValueOnce(summary)
    .mockResolvedValueOnce(receipt)
    .mockResolvedValue({ ...summary, redemption: receipt, can_redeem: false })
  const onUsageChange = vi.fn()
  window.addEventListener(usageChangedEvent, onUsageChange)
  try {
    render(<ReferralRewards />)
    expect(await screen.findByLabelText('Your referral code')).toHaveValue('MY-CODE')
    const input = screen.getByLabelText('Referral code from a friend')
    fireEvent.change(input, { target: { value: ' ABC123 ' } })
    fireEvent.click(screen.getByRole('button', { name: 'Redeem code' }))
    expect(await screen.findByRole('status')).toHaveTextContent('Referral redeemed')
    expect(screen.queryByLabelText('Referral code from a friend')).toBeNull()
    expect(onUsageChange).toHaveBeenCalledTimes(1)
    expect(requestJson).toHaveBeenCalledWith('/api/billing/referral/redeem', expect.objectContaining({
      method: 'POST',
      body: JSON.stringify({ code: 'ABC123' }),
    }))
  } finally {
    window.removeEventListener(usageChangedEvent, onUsageChange)
  }
})

it('keeps the form usable when a code is rejected', async () => {
  vi.mocked(requestJson).mockResolvedValueOnce(summary).mockRejectedValueOnce(new Error('Referral code not found'))
  render(<ReferralRewards />)
  const input = await screen.findByLabelText('Referral code from a friend')
  const submit = screen.getByRole('button', { name: 'Redeem code' })
  expect(submit).toBeDisabled()
  fireEvent.change(input, { target: { value: 'INVALID' } })
  fireEvent.click(submit)
  expect(await screen.findByRole('alert')).toHaveTextContent('Referral code not found')
  expect(input).toHaveValue('INVALID')
  expect(submit).toBeEnabled()
  expect(screen.queryByRole('status')).toBeNull()
})

it.each([
  { enabled: false, authenticated: true },
  { enabled: true, authenticated: false },
])('hides referrals without a signed-in account (%j)', state => {
  vi.mocked(useAuthStatus).mockReturnValue({ ...signedIn, ...state })
  render(<ReferralRewards />)
  expect(screen.queryByText('Referral rewards')).toBeNull()
  expect(requestJson).not.toHaveBeenCalled()
})
