'use client'

import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { requestJson } from '@/shared/api/client'
import { StudySnapshot } from './StudySnapshot'
import type { Share, Snapshot } from './types'

type Source = 'notebooks' | 'question-banks' | 'mastery-paths'
type Preview = { snapshot: Snapshot; fingerprint: string }

export function PublishStudyLink({ source, sourceId }: { source: Source; sourceId: string }) {
  const { t } = useTranslation()
  const [preview, setPreview] = useState<Preview | null>(null)
  const [link, setLink] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function submit(publish: boolean) {
    setBusy(true)
    setError('')
    try {
      const options = {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          source,
          key: sourceId,
          ...(publish && preview ? { fingerprint: preview.fingerprint } : {}),
        }),
      }
      if (publish) {
        const result = await requestJson<Share>('/api/share-links', options)
        setLink(new URL('/share/' + result.token, window.location.origin).href)
        setPreview(null)
      } else {
        setLink('')
        setPreview(await requestJson<Preview>('/api/share-links/preview', options))
      }
    } catch (e) {
      setPreview(null)
      setError(e instanceof Error ? e.message : t('Unable to share study material'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div>
      <button
        type="button"
        disabled={busy}
        className="rounded-md border border-border px-2 py-1 text-sm"
        onClick={() => void submit(false)}
      >
        {t('Share publicly')}
      </button>
      {preview && (
        <section
          aria-label={t('Public preview')}
          className="my-3 max-w-xl rounded-md border border-border bg-card p-4"
        >
          <p className="mb-3 text-sm">
            {t(
              'Review the text below. Anyone with the link can read it, and search engines may index it.'
            )}
          </p>
          <div className="max-h-72 overflow-auto">
            <StudySnapshot snapshot={preview.snapshot} />
          </div>
          <div className="mt-4 flex gap-3">
            <button disabled={busy} onClick={() => void submit(true)}>
              {t('Publish this snapshot')}
            </button>
            <button disabled={busy} onClick={() => setPreview(null)}>
              {t('Cancel')}
            </button>
          </div>
        </section>
      )}
      {link && (
        <div className="my-2 grid gap-1">
          <label>
            {t('Public link')} <input readOnly value={link} onFocus={e => e.target.select()} />
          </label>
          <a href="/settings/public-links" className="underline">
            {t('Manage public links')}
          </a>
        </div>
      )}
      {error && <p role="alert">{error}</p>}
    </div>
  )
}
