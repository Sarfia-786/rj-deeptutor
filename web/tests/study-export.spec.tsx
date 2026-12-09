import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import { StudyExport } from '@/features/exports/StudyExport'
import { requestBlob } from '@/shared/api/client'

vi.mock('@/shared/api/client', () => ({ requestBlob: vi.fn() }))
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (s: string) => s }) }))

it('requests the chosen format for the displayed source and shows download errors', async () => {
  vi.mocked(requestBlob).mockRejectedValue(new Error('Study material not found'))
  render(<StudyExport source="mastery-paths" sourceId="My path" title="Algebra" />)
  fireEvent.change(screen.getByRole('combobox'), { target: { value: 'apkg' } })
  expect(await screen.findByRole('alert')).toHaveTextContent('Study material not found')
  await waitFor(() => expect(requestBlob).toHaveBeenCalledWith('/api/exports/mastery-paths/My%20path?format=apkg'))
})
