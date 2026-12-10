import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { PublishStudyLink } from '@/features/shares/PublishStudyLink'
import PublicLinksPanel from '@/features/shares/PublicLinksPanel'
import { requestJson, requestVoid } from '@/shared/api/client'
import { isAuthExempt } from '@/lib/proxy-policy'

vi.mock('@/shared/api/client', () => ({ requestJson: vi.fn(), requestVoid: vi.fn() }))
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (s: string) => s }) }))
afterEach(() => {
  cleanup()
  vi.resetAllMocks()
})

it('publishes only after the owner reviews the actual snapshot', async () => {
  const snapshot = {
    kind: 'Notebook',
    title: 'Matter',
    description: 'Solids',
    sections: [{ heading: 'Mass', body: 'Measured in grams' }],
  }
  const fingerprint = 'c'.repeat(64)
  vi.mocked(requestJson)
    .mockResolvedValueOnce({ snapshot, fingerprint })
    .mockResolvedValueOnce({ token: 't'.repeat(43) })
  render(<PublishStudyLink source="notebooks" sourceId="private-id" />)
  fireEvent.click(screen.getByRole('button', { name: 'Share publicly' }))
  expect(await screen.findByText('Measured in grams')).toBeTruthy()
  expect(requestJson).toHaveBeenCalledTimes(1)
  fireEvent.click(screen.getByRole('button', { name: 'Publish this snapshot' }))
  expect(await screen.findByRole('textbox', { name: 'Public link' })).toHaveValue(
    window.location.origin + '/share/' + 't'.repeat(43)
  )
  expect(requestJson).toHaveBeenLastCalledWith(
    '/api/share-links',
    expect.objectContaining({
      body: JSON.stringify({ source: 'notebooks', key: 'private-id', fingerprint }),
    })
  )
})

it('revokes an owned link and removes it from settings', async () => {
  vi.mocked(requestJson).mockResolvedValue([{ title: 'Matter', token: 'safe', created_at: 1 }])
  vi.mocked(requestVoid).mockResolvedValue(undefined)
  render(<PublicLinksPanel />)
  expect(await screen.findByRole('link', { name: 'Matter' })).toHaveAttribute('href', '/share/safe')
  fireEvent.click(screen.getByRole('button', { name: 'Revoke link' }))
  await waitFor(() => expect(screen.queryByRole('link', { name: 'Matter' })).toBeNull())
  expect(requestVoid).toHaveBeenCalledWith('/api/share-links/safe', { method: 'DELETE' })
})

it('exempts only the public page, keeping settings and adjacent paths protected', () => {
  expect(isAuthExempt('/share/' + 'a'.repeat(43))).toBe(true)
  expect(isAuthExempt('/settings/public-links')).toBe(false)
  expect(isAuthExempt('/share/admin/settings')).toBe(false)
  expect(isAuthExempt('/api/share-links')).toBe(false)
})
