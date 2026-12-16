import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { PersonalProviders } from '@/features/billing/PersonalProviders'
import { requestJson, requestVoid } from '@/shared/api/client'

vi.mock('@/shared/api/client', () => ({ requestJson: vi.fn(), requestVoid: vi.fn() }))
vi.mock('@/hooks/useAuthStatus', () => ({
  useAuthStatus: () => ({ enabled: true, authenticated: true, userId: 'learner' }),
}))
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (v: string) => v }) }))
afterEach(() => {
  cleanup()
  vi.resetAllMocks()
})

it('submits personal keys, then clears the credential inputs', async () => {
  vi.mocked(requestJson)
    .mockResolvedValueOnce({ supported: ['openrouter'], providers: [] })
    .mockResolvedValueOnce({
      provider: 'openrouter',
      model: 'large',
      economy_model: 'small',
      key_count: 2,
    })
  render(<PersonalProviders />)
  fireEvent.change(await screen.findByLabelText('Primary chat model'), {
    target: { value: 'large' },
  })
  fireEvent.change(screen.getByLabelText(/Economy model/), { target: { value: 'small' } })
  fireEvent.change(screen.getByLabelText('API key 1'), { target: { value: 'fixture-a' } })
  fireEvent.click(screen.getByText('Add another API key'))
  fireEvent.change(screen.getByLabelText('API key 2'), { target: { value: 'fixture-b' } })
  fireEvent.click(screen.getByText('Save provider'))
  await waitFor(() => expect(screen.getByLabelText('API key 1')).toHaveValue(''))
  expect(screen.getByLabelText('API key 1')).toHaveAttribute('type', 'password')
  expect(requestJson).toHaveBeenCalledWith(
    '/api/settings/byok/openrouter',
    expect.objectContaining({
      method: 'PUT',
      body: JSON.stringify({
        model: 'large',
        economy_model: 'small',
        keys: ['fixture-a', 'fixture-b'],
      }),
    })
  )
  fireEvent.click(screen.getByText('Remove provider'))
  await waitFor(() => expect(screen.queryByText('Remove provider')).toBeNull())
  expect(requestVoid).toHaveBeenCalledWith('/api/settings/byok/openrouter', { method: 'DELETE' })
})

it('offers a retry before rendering a malformed provider inventory', async () => {
  vi.mocked(requestJson)
    .mockResolvedValueOnce({})
    .mockResolvedValueOnce({ supported: ['openai'], providers: [] })
  render(<PersonalProviders />)
  expect(await screen.findByRole('alert')).toHaveTextContent('Unable to load billing details.')
  fireEvent.click(screen.getByRole('button', { name: 'Retry' }))
  expect(await screen.findByLabelText('Primary chat model')).toBeVisible()
})
