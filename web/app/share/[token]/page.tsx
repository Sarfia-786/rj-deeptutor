import type { Metadata } from 'next'
import { notFound } from 'next/navigation'
import { cache } from 'react'
import { StudySnapshot } from '@/features/shares/StudySnapshot'
import type { Snapshot } from '@/features/shares/types'
import { apiFetch } from '@/shared/api/client'
import { resolveBackendApiBase } from '@/lib/backend-runtime-config'

type Props = { params: Promise<{ token: string }> }

const getSnapshot = cache(async (token: string): Promise<Snapshot> => {
  if (!/^[A-Za-z0-9_-]{43}$/.test(token)) notFound()
  const response = await apiFetch(new URL('/api/shares/' + token, resolveBackendApiBase()), {
    cache: 'no-store',
    credentials: 'omit',
    skipAuthRedirect: true,
    redirect: 'error',
  })
  if (response.status === 404) notFound()
  if (!response.ok) throw new Error('The shared study page is unavailable')
  return response.json()
})

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const snapshot = await getSnapshot((await params).token)
  const title = snapshot.title + ' | RJ DeepTutor'
  const description = (
    snapshot.description ||
    snapshot.sections[0]?.heading ||
    snapshot.kind
  ).slice(0, 200)
  return {
    title,
    description,
    openGraph: { type: 'article', title, description, siteName: 'RJ DeepTutor' },
  }
}

export default async function SharedStudyPage({ params }: Props) {
  const snapshot = await getSnapshot((await params).token)
  return (
    <main className="mx-auto max-w-3xl px-6 py-10">
      <StudySnapshot snapshot={snapshot} />
      <footer className="mt-10 border-t border-border pt-6">
        <a className="font-medium underline" href="/register">
          Study this in RJ DeepTutor — Try Free
        </a>
      </footer>
    </main>
  )
}
