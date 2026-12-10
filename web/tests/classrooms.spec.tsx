import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import JoinClassroom from '@/app/(utility)/classrooms/join/page'
import ClassroomsPanel from '@/features/classrooms/ClassroomsPanel'
import { requestJson } from '@/shared/api/client'

vi.mock('@/shared/api/client', () => ({ requestJson: vi.fn(), requestVoid: vi.fn() }))
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (s: string) => s }) }))
afterEach(() => {
  cleanup()
  window.history.replaceState(null, '', '/')
  vi.resetAllMocks()
})

it('redeems the fragment only when the learner accepts', async () => {
  window.history.replaceState(null, '', '/classrooms/join#sample-token')
  vi.mocked(requestJson).mockResolvedValue({ id: 'room', role: 'member' })
  render(<JoinClassroom />)
  const accept = await screen.findByRole('button', { name: 'Accept invitation' })
  expect(requestJson).not.toHaveBeenCalled()
  fireEvent.click(accept)
  expect(await screen.findByRole('link', { name: 'Open classrooms' })).toHaveAttribute(
    'href',
    '/settings/classrooms'
  )
  expect(window.location.hash).toBe('')
  expect(requestJson).toHaveBeenCalledWith(
    '/api/team-workspaces/join',
    expect.objectContaining({ body: JSON.stringify({ token: 'sample-token' }) })
  )
})

it('shows a learner their seats and read-only documents', async () => {
  const room = { id: 'r1', name: 'Physics', role: 'member' }
  vi.mocked(requestJson).mockImplementation(async url => {
    if (url === '/api/team-workspaces') return [room]
    if (String(url).endsWith('/documents')) return ['Week 1.pdf']
    return {
      ...room,
      viewer: 'student',
      members: [{ account: 'student', role: 'member' }],
      invites: [],
      shares: [{ id: 's1', name: 'Notes', publisher: 'teacher' }],
      seats_used: 2,
      seat_limit: 10,
    }
  })
  render(<ClassroomsPanel />)
  fireEvent.click(await screen.findByRole('button', { name: 'View documents' }))
  await waitFor(() =>
    expect(screen.getByRole('link', { name: 'Week 1.pdf' })).toHaveAttribute(
      'href',
      '/api/team-workspaces/r1/shares/s1/file?name=Week%201.pdf'
    )
  )
  expect(screen.queryByRole('button', { name: 'Create invitation' })).toBeNull()
})
